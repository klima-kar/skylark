"""Speech: what the assistant passes to its ``speak`` tool, read aloud with Piper (CPU, local).

``Speaker.say(text)`` cleans the text for speech (no markdown, links or paths), synthesizes it in a
persistent Piper worker and plays it with pw-play.
``stop()`` silences it at once (a new button press calls it: barge-in).
"""

from __future__ import annotations

import json
import logging
import os
import re
import signal
import subprocess
import threading
from pathlib import Path

from skylark.paths import RUNTIME_DIR, STATE_DIR
from skylark.i18n import tr

log = logging.getLogger("skylark.tts")

WORKER = Path(__file__).with_name("piper_worker.py")
MAX_CHARS = 12000  # an article read on request


def plain_speech(text: str) -> str:
    text = re.sub(r"```.*?```", " ", text, flags=re.S)
    text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text)  # [label](url) -> label
    text = re.sub(r"https?://\S+", " ", text)
    text = re.sub(r"`([^`]*)`", r"\1", text)
    text = re.sub(r"(?m)^\s*(?:[-*•]|\d+\.|#+)\s*", "", text)  # bullets, numbers, headings
    text = re.sub(r"[*_~|>#]", "", text)
    text = re.sub(r"(?:~|\.)?/(?:[\w.-]+/)+[\w.-]*", " ", text)  # file paths
    text = re.sub(r"\b(?:mcp:)?[0-9a-f]{8}-[0-9a-f-]{27,}\b", " ", text)  # ids
    text = re.sub(r"\s+", " ", text)
    text = re.sub(r"\s+([,.;:!?])", r"\1", text)
    text = re.sub(r",\s*(?=[,.;:!?])", "", text)
    return text.strip()


def first_paragraph(text: str, limit: int = 260) -> str:
    """The gist of a written reply, for the screen or a spoken notice: its first paragraph, in whole
    sentences where they fit."""
    text = plain_speech(re.split(r"\n\s*\n|(?m:^\s*---+\s*$)", text.strip(), maxsplit=1)[0])
    if len(text) <= limit:
        return text
    cut = text[:limit]
    end = max(cut.rfind(". "), cut.rfind("? "), cut.rfind("! "))
    return cut[: end + 1] if end > limit // 4 else cut.rsplit(" ", 1)[0] + "…"


TTS_MAX_GAIN = 0.28  # WHY: Piper output is peak-normalized; full scale was far too loud


def gain(level: float) -> float:
    """Menu level 0–1 → playback gain. Quadratic, so the steps sound even: 60% = 0.10, 100% = 0.28."""
    level = max(0.0, min(1.0, level))
    return TTS_MAX_GAIN * level * level


class Speaker:
    def __init__(self, python: Path, voice: Path) -> None:
        self.python = python
        self.voice = voice
        self._proc: subprocess.Popen | None = None
        self._player: subprocess.Popen | None = None
        self._player_pid: int | None = None
        self._streaming = False
        self._stop_seq = 0
        self._lock = threading.Lock()
        self._n = 0
        self.speaking = False
        self.last_text = ""
        self.error: str | None = None

    def use(self, python: Path, voice: Path) -> None:
        """Another voice, from the next sentence on."""
        self.stop()
        with self._lock:
            self.python, self.voice, self.error = python, voice, None
            proc, self._proc = self._proc, None
        if proc and proc.poll() is None:
            proc.terminate()

    def _worker(self) -> subprocess.Popen:
        if self._proc and self._proc.poll() is None:
            return self._proc
        if not self.python.exists() or not self.voice.exists():
            raise OSError(tr("Piper ({python}) or the voice ({voice}) is missing", python=self.python, voice=self.voice))
        STATE_DIR.mkdir(parents=True, exist_ok=True)
        self._proc = subprocess.Popen(
            [str(self.python), "-I", str(WORKER), "--voice", str(self.voice)],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=open(STATE_DIR / "worker-tts.log", "w"), text=True, bufsize=1,
        )
        assert self._proc.stdout
        ready = json.loads(self._proc.stdout.readline() or "{}")
        if ready.get("event") != "ready":
            raise OSError(tr("Piper did not start (worker-tts.log)"))
        self._streaming = bool(ready.get("streaming"))
        log.info("piper ready in %.2f s (%s, stream=%s)", ready.get("load_s", 0), self.voice.name, self._streaming)
        return self._proc

    def warm(self) -> None:
        try:
            with self._lock:
                self._worker()
        except OSError as ex:
            self.error = str(ex)

    def _kill_pid(self, pid: int | None) -> None:
        if pid is not None:
            try:
                os.kill(pid, signal.SIGTERM)
            except OSError:
                pass

    def say(self, text: str, speed: float, on_change=lambda: None, volume: float = 0.6,
            after: bool = False) -> bool:
        """Read ``text`` aloud (blocking until done or stopped). False if nothing was said.
        ``after``: wait for what is being said now instead of cutting it off."""
        text = plain_speech(text)[:MAX_CHARS]
        if not text:
            return False
        if not after:
            self.stop()
        seq = self._stop_seq
        with self._lock:
            if self._stop_seq != seq:  # stopped, or replaced, while it waited
                return False
            try:
                proc = self._worker()
                self._n += 1
                assert proc.stdin and proc.stdout
                if self._streaming:
                    req = {
                        "id": self._n,
                        "text": text,
                        "length_scale": 1.0 / max(0.5, speed),
                        "volume": gain(volume),
                    }
                    proc.stdin.write(json.dumps(req) + "\n")
                    proc.stdin.flush()
                    self.last_text = text
                    reply: dict = {}
                    while True:
                        raw = proc.stdout.readline()
                        if not raw:
                            raise OSError("Piper worker exited unexpectedly")
                        msg = json.loads(raw)
                        if msg.get("event") == "playing":
                            pid = msg.get("pid")
                            self._player_pid = pid
                            if self._stop_seq != seq:
                                self._kill_pid(pid)
                            else:
                                self.speaking = True
                                on_change()
                            continue
                        reply = msg
                        break
                    self._player_pid = None
                    if self.speaking:
                        self.speaking = False
                        on_change()
                    if not reply.get("ok"):
                        self.error = reply.get("error", "?")
                        log.error("tts failed: %s", self.error)
                        return False
                    log.info("tts first %d ms (total %.1f s%s): %s",
                             reply.get("first_ms", 0), reply.get("seconds", 0),
                             ", stopped" if reply.get("stopped") else "", text[:80])
                    return True
                RUNTIME_DIR.mkdir(parents=True, exist_ok=True)
                out = RUNTIME_DIR / f"tts-{self._n % 4}.wav"
                proc.stdin.write(json.dumps({"id": self._n, "text": text, "out": str(out),
                                             "length_scale": 1.0 / max(0.5, speed)}) + "\n")
                proc.stdin.flush()
                reply = json.loads(proc.stdout.readline() or "{}")
            except (OSError, ValueError) as ex:
                self._player_pid = None
                if self.speaking:
                    self.speaking = False
                    on_change()
                self.error = str(ex)
                log.error("tts failed: %s", ex)
                if self._proc:
                    self._proc.kill()
                return False
            if not reply.get("ok"):
                self.error = reply.get("error", "?")
                log.error("tts failed: %s", self.error)
                return False
            log.info("tts %d ms for %.1f s of speech: %s", reply.get("ms", 0), reply.get("seconds", 0), text[:80])
            self.last_text = text
            self._player = subprocess.Popen(["pw-play", "--media-role", "Assistant", f"--volume={gain(volume):.4f}", str(out)],
                                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            player = self._player
        self.speaking = True
        on_change()
        player.wait()
        self.speaking = False
        on_change()
        return True

    def stop(self) -> None:
        self._stop_seq += 1
        self._kill_pid(self._player_pid)
        p = self._player
        if p and p.poll() is None:
            p.terminate()

    def close(self) -> None:
        self.stop()
        if self._proc and self._proc.poll() is None:
            try:
                assert self._proc.stdin
                self._proc.stdin.write('{"cmd": "quit"}\n')
                self._proc.stdin.flush()
            except OSError:
                pass
            self._proc.terminate()
