import itertools
import json
import logging
import os
import signal
import subprocess
import threading
from collections.abc import Callable
from contextlib import suppress
from pathlib import Path
from typing import Any

from skylark.i18n import tr
from skylark.paths import STATE_DIR
from skylark.voice.speech_text import plain_speech

log = logging.getLogger("skylark.tts")

_WORKER = Path(__file__).with_name("piper_worker.py")
_LONGEST_TEXT = 12000
_SLOWEST_SPEED = 0.5
_GAIN_AT_FULL_VOLUME = 0.28

Message = dict[str, Any]


def gain(volume: float) -> float:
    volume = max(0.0, min(1.0, volume))
    return _GAIN_AT_FULL_VOLUME * volume * volume


class Speaker:
    def __init__(self, python: Path, voice: Path) -> None:
        self.python = python
        self.voice = voice
        self.speaking = False
        self.last_text = ""
        self.error: str | None = None
        self._worker: subprocess.Popen | None = None
        self._player: int | None = None
        self._stops = 0
        self._numbers = itertools.count(1)
        self._lock = threading.Lock()

    def use(self, python: Path, voice: Path) -> None:
        self.stop()
        with self._lock:
            self.python, self.voice, self.error = python, voice, None
            if self._worker:
                self._worker.terminate()
            self._worker = None

    def warm(self) -> None:
        try:
            with self._lock:
                self._running_worker()
        except (OSError, ValueError) as error:
            self.error = str(error)

    def say(
        self,
        text: str,
        speed: float,
        on_change: Callable[[], None] = lambda: None,
        volume: float = 0.6,
        after: bool = False,
    ) -> bool:
        text = plain_speech(text)[:_LONGEST_TEXT]
        if not text:
            return False
        if not after:
            self.stop()
        stops = self._stops
        with self._lock:
            if self._stops != stops:
                return False
            request = {
                "id": next(self._numbers),
                "text": text,
                "length_scale": 1.0 / max(_SLOWEST_SPEED, speed),
                "volume": gain(volume),
            }
            return self._read_aloud(request, stops, on_change)

    def stop(self) -> None:
        self._stops += 1
        _terminate(self._player)

    def close(self) -> None:
        self.stop()
        if self._worker and self._worker.poll() is None:
            with suppress(OSError):
                _send(self._worker, {"cmd": "quit"})
            self._worker.terminate()

    def _read_aloud(self, request: Message, stops: int, on_change: Callable[[], None]) -> bool:
        try:
            worker = self._running_worker()
            _send(worker, request)
            self.last_text = request["text"]
            reply = _receive(worker)
            if reply.get("event") == "playing":
                self._playing(reply["pid"], stops, on_change)
                reply = _receive(worker)
        except (OSError, ValueError) as error:
            if self._worker:
                self._worker.kill()
                self._worker = None
            reply = {"error": str(error)}
        self._finished(on_change)
        return self._judge(reply)

    def _playing(self, player: int, stops: int, on_change: Callable[[], None]) -> None:
        self._player = player
        if self._stops != stops:
            _terminate(player)
            return
        self.speaking = True
        on_change()

    def _finished(self, on_change: Callable[[], None]) -> None:
        self._player = None
        if self.speaking:
            self.speaking = False
            on_change()

    def _judge(self, reply: Message) -> bool:
        if not reply.get("ok"):
            self.error = reply.get("error", "?")
            log.error("tts failed: %s", self.error)
            return False
        stopped = ", stopped" if reply["stopped"] else ""
        beginning = self.last_text[:80]
        log.info(
            "tts first %d ms (total %.1f s%s): %s", reply["first_ms"], reply["seconds"], stopped, beginning
        )
        return True

    def _running_worker(self) -> subprocess.Popen:
        if self._worker is None or self._worker.poll() is not None:
            self._worker = self._start_worker()
        return self._worker

    def _start_worker(self) -> subprocess.Popen:
        if not self.python.exists() or not self.voice.exists():
            raise OSError(
                tr("Piper ({python}) or the voice ({voice}) is missing", python=self.python, voice=self.voice)
            )
        STATE_DIR.mkdir(parents=True, exist_ok=True)
        with (STATE_DIR / "worker-tts.log").open("w") as errors:
            worker = subprocess.Popen(
                [str(self.python), "-I", str(_WORKER), "--voice", str(self.voice)],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=errors,
                text=True,
                bufsize=1,
            )
        ready = json.loads(worker.stdout.readline() or "{}")
        if ready.get("event") != "ready":
            worker.kill()
            raise OSError(tr("Piper did not start (worker-tts.log)"))
        log.info("piper ready in %.2f s (%s)", ready["load_s"], self.voice.name)
        return worker


def _send(worker: subprocess.Popen, message: Message) -> None:
    worker.stdin.write(json.dumps(message) + "\n")
    worker.stdin.flush()


def _receive(worker: subprocess.Popen) -> Message:
    line = worker.stdout.readline()
    if not line:
        raise OSError("Piper worker exited unexpectedly")
    return json.loads(line)


def _terminate(player: int | None) -> None:
    if player is not None:
        with suppress(OSError):
            os.kill(player, signal.SIGTERM)
