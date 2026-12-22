"""Microphone capture (pw-record) and the start/stop sounds."""

from __future__ import annotations

import json
import math
import shutil
import subprocess
import threading
import time
import wave
from collections import deque
from collections.abc import Callable
from pathlib import Path

import numpy as np

from skylark.i18n import tr

RATE = 16000
CHUNK = 320  # 20 ms


def microphones() -> list[tuple[str, str]]:
    """PipeWire's inputs: (name for the settings, what people call it)."""
    try:
        nodes = json.loads(subprocess.run(["pw-dump"], capture_output=True, timeout=5).stdout)
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return []
    props = [((o.get("info") or {}).get("props") or {}) for o in nodes if isinstance(o, dict)]
    return [(p["node.name"], p.get("node.description") or p["node.name"]) for p in props
            if p.get("media.class") in ("Audio/Source", "Audio/Source/Virtual") and p.get("node.name")]


class Recorder:
    """One recording: started on press, stopped on release; ``level`` (0..1) for the tray.

    With ``on_phrase`` it also cuts the recording at pauses while it runs: after at least
    ``min_phrase_s`` of speech, ``pause_s`` of silence ends a phrase, which goes to
    ``on_phrase(audio)`` at once (it returns False to keep the phrase going, e.g. on the CPU).
    Speech is told from silence by energy over an adaptive noise floor; the worker's Silero VAD
    checks each phrase again.
    """

    def __init__(
        self,
        max_seconds: float,
        on_level: Callable[[float], None],
        on_limit: Callable[[], None],
        on_phrase: Callable[[np.ndarray], bool] | None = None,
        pause_s: float = 0.7,
        min_phrase_s: float = 0.75,
        max_phrase_s: float = 25.0,
        source: str = "",
    ):
        self.source = source  # PipeWire's name of a microphone; "" (or one that is unplugged) = the default one
        self.max_seconds = max_seconds
        self.on_level = on_level
        self.on_limit = on_limit
        self.on_phrase = on_phrase
        self.pause_s = pause_s
        self.min_phrase_s = min_phrase_s
        self.max_phrase_s = max_phrase_s
        self._chunks: list[np.ndarray] = []
        self._cut = 0  # samples already sent as phrases
        self._proc: subprocess.Popen | None = None
        self._thread: threading.Thread | None = None
        self.started = 0.0
        self.error: str | None = None
        self.phrases = 0
        self._silence_s = 0.0

    def start(self) -> None:
        self.started = time.monotonic()
        self._proc = subprocess.Popen(
            ["pw-record", "--rate", str(RATE), "--channels", "1", "--format", "f32",
             "--latency", "20ms", "--media-role", "Communication", "--raw", *(["--target", self.source] if self.source else []), "-"],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        self._thread = threading.Thread(target=self._read, daemon=True, name="recorder")
        self._thread.start()

    def _read(self) -> None:
        assert self._proc and self._proc.stdout
        peak = 0.0
        limit_hit = False
        history: deque[float] = deque(maxlen=200)  # 4 s of chunk RMS for the noise floor
        total = 0
        speech_s = 0.0  # speech in the current phrase
        silence_s = 0.0  # trailing silence
        while True:
            data = self._proc.stdout.read(CHUNK * 4)
            if not data:
                break
            a = np.frombuffer(data[: len(data) // 4 * 4], dtype=np.float32)
            self._chunks.append(a)
            total += a.size
            secs = a.size / RATE
            rms = float(np.sqrt(np.mean(a * a))) if a.size else 0.0
            # WHY: speech RMS sits around 0.01-0.1; a log scale makes quiet speech still move the icon.
            level = max(0.0, min(1.0, (20 * math.log10(rms + 1e-9) + 55) / 40))
            peak = max(level, peak * 0.85)
            self.on_level(peak)

            history.append(rms)
            floor = float(np.percentile(history, 15)) if len(history) > 10 else 0.002
            if rms > max(floor * 3.5, 0.004):
                speech_s += secs
                silence_s = 0.0
            else:
                silence_s += secs
            self._silence_s = silence_s
            phrase_s = (total - self._cut) / RATE
            pause = self.pause_s if phrase_s < self.max_phrase_s else 0.25
            if self.on_phrase and speech_s >= self.min_phrase_s and (silence_s >= pause or phrase_s > 29):
                # WHY: cut in the middle of the pause so neither phrase loses a word's tail or onset.
                cut = total - int(silence_s / 2 * RATE)
                audio = self._slice(self._cut, cut)
                if self.on_phrase(audio):
                    self._cut = cut
                    self.phrases += 1
                    speech_s = 0.0
            if not limit_hit and time.monotonic() - self.started > self.max_seconds:
                limit_hit = True
                self.on_limit()
        if self._proc.wait() not in (0, -15) and not self._chunks:
            err = self._proc.stderr.read().decode(errors="replace").strip() if self._proc.stderr else ""
            self.error = err or tr("pw-record ended with code {code}", code=self._proc.returncode)

    def _slice(self, start: int, end: int) -> np.ndarray:
        audio = np.concatenate(self._chunks) if self._chunks else np.zeros(0, dtype=np.float32)
        return audio[start:end]

    def stop(self) -> np.ndarray:
        """Stop and return what was not sent as a phrase yet (float32, 16 kHz mono)."""
        if self._proc and self._proc.poll() is None:
            # WHY: keep up to 140 ms after speech ends so the last syllable isn't clipped,
            # but don't sleep at all when the user already paused before releasing the button.
            tail = max(0.0, 0.14 - self._silence_s)
            if tail > 0.005:
                time.sleep(tail)
            self._proc.terminate()
        if self._thread:
            self._thread.join(timeout=2)
        return self._slice(self._cut, 1 << 62)

    def all_audio(self) -> np.ndarray:
        return self._slice(0, 1 << 62)

    @property
    def duration(self) -> float:
        return time.monotonic() - self.started if self.started else 0.0


def _tone(path: Path, notes: list[tuple[float, float, float]], volume: float) -> None:
    """Soft mallet notes (marimba-like): (frequency, start s, loudness 0..1) each.

    A sine with a quiet octave, a 4 ms attack and an exponential decay: a gentle "tock",
    not a beep. Notes overlap so a two-note figure sounds like one gesture.
    """
    rate = 48000
    tail = 0.35
    t = np.arange(int(rate * tail)) / rate
    out = np.zeros(int(rate * max(start for _, start, _ in notes)) + t.size + 1, dtype=np.float64)
    attack = np.minimum(1.0, t / 0.004)
    for freq, start, loud in notes:
        env = attack * np.exp(-t / 0.07)
        wave_ = np.sin(2 * np.pi * freq * t) + 0.12 * np.sin(4 * np.pi * freq * t) * np.exp(-t / 0.02)
        i = int(rate * start)
        out[i : i + t.size] += wave_ * env * loud
    out *= volume * 0.5 / max(1.0, float(np.abs(out).max()))
    fade = np.minimum(1.0, (out.size - np.arange(out.size)) / (rate * 0.02))
    pcm = (out * fade * 32767).astype("<i2")
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(pcm.tobytes())


class Sounds:
    def __init__(self, folder: Path, volume: float) -> None:
        folder.mkdir(parents=True, exist_ok=True)
        tag = f"v2-{round(volume * 100)}"
        names = ("start", "stop", "cancel", "error", "assistant", "assistant_continue", "sent")
        self.files = {name: folder / f"{name}-{tag}.wav" for name in names}
        notes = {
            "start": [(784, 0.0, 0.8), (1046, 0.05, 0.6)],  # G5 -> C6, rising: listening
            "stop": [(1046, 0.0, 0.6), (784, 0.05, 0.5)],  # C6 -> G5, falling: got it
            "cancel": [(659, 0.0, 0.5)],  # one low tock: nothing done
            "error": [(523, 0.0, 0.7), (392, 0.09, 0.7)],  # C5 -> G4
            "assistant": [(784, 0.0, 0.7), (988, 0.05, 0.6), (1318, 0.10, 0.5)],  # G B E: to the assistant
            "assistant_continue": [(784, 0.0, 0.7), (988, 0.05, 0.6)],  # G B: back to the same thread
            "sent": [(1318, 0.0, 0.5), (1568, 0.06, 0.4)],  # sent to T3
        }
        for name, path in self.files.items():
            if not path.exists():
                _tone(path, notes[name], volume)
        self.player = shutil.which("pw-play")

    def play(self, name: str) -> None:
        if self.player:
            subprocess.Popen([self.player, "--media-role", "Notification", str(self.files[name])],
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
