import json
import math
import signal
import subprocess
import threading
import time
from collections.abc import Callable
from typing import Any

import numpy as np

from skylark.i18n import tr
from skylark.speech.phrases import PhraseDetector

RATE = 16000
_CHUNK_SAMPLES = RATE // 50
_SAMPLE_BYTES = 4
_LAST_SYLLABLE_SECONDS = 0.14
_NEGLIGIBLE_SECONDS = 0.005
_LEVEL_DECAY = 0.85


class Recorder:
    def __init__(
        self,
        max_seconds: float,
        on_level: Callable[[float], None],
        on_limit: Callable[[], None],
        on_phrase: Callable[[np.ndarray, Any], bool],
        on_lull: Callable[[np.ndarray], Any] = lambda _audio: None,
        pause_s: float = 0.7,
        source: str = "",
    ) -> None:
        self.max_seconds = max_seconds
        self.source = source
        self.started = 0.0
        self.phrases = 0
        self.draft: Any = None
        self.error: str | None = None
        self._on_level = on_level
        self._on_limit = on_limit
        self._on_phrase = on_phrase
        self._on_lull = on_lull
        self._detector = PhraseDetector(pause_s)
        self._chunks: list[np.ndarray] = []
        self._recorded = 0
        self._sent = 0
        self._level = 0.0
        self._limit_reached = False
        self._process: subprocess.Popen | None = None
        self._reader = threading.Thread(target=self._read, daemon=True, name="recorder")

    @property
    def duration(self) -> float:
        return time.monotonic() - self.started if self.started else 0.0

    def start(self) -> None:
        self.started = time.monotonic()
        self._process = subprocess.Popen(
            _pipewire_command(self.source), stdout=subprocess.PIPE, stderr=subprocess.PIPE
        )
        self._reader.start()

    def stop(self) -> np.ndarray:
        if self._process and self._process.poll() is None:
            self._detector.about_to_end = True
            self._wait_for_the_last_syllable()
            self._process.terminate()
        if self._reader.is_alive():
            self._reader.join(timeout=2)
        return self.all_audio()[self._sent :]

    def all_audio(self) -> np.ndarray:
        return np.concatenate(self._chunks) if self._chunks else np.zeros(0, dtype=np.float32)

    def _wait_for_the_last_syllable(self) -> None:
        remaining = _LAST_SYLLABLE_SECONDS - self._detector.silence_seconds
        if remaining > _NEGLIGIBLE_SECONDS:
            time.sleep(remaining)

    def _read(self) -> None:
        with self._process:
            while data := self._process.stdout.read(_CHUNK_SAMPLES * _SAMPLE_BYTES):
                whole_samples = len(data) // _SAMPLE_BYTES * _SAMPLE_BYTES
                self._take(np.frombuffer(data[:whole_samples], dtype=np.float32))
            self._note_failure(self._process.wait())

    def _take(self, chunk: np.ndarray) -> None:
        self._chunks.append(chunk)
        self._recorded += chunk.size
        loudness = float(np.sqrt(np.mean(chunk * chunk))) if chunk.size else 0.0
        self._show_level(loudness)
        self._detector.hear(loudness, chunk.size / RATE)
        self._draft_in_a_lull()
        if self._detector.phrase_ended((self._recorded - self._sent) / RATE):
            self._offer_phrase()
        if not self._limit_reached and self.duration > self.max_seconds:
            self._limit_reached = True
            self._on_limit()

    def _show_level(self, loudness: float) -> None:
        self._level = max(_perceived_level(loudness), self._level * _LEVEL_DECAY)
        self._on_level(self._level)

    def _draft_in_a_lull(self) -> None:
        if not self._detector.in_lull:
            self.draft = None
        elif self.draft is None:
            self.draft = self._on_lull(self.all_audio()[self._sent :])

    def _offer_phrase(self) -> None:
        middle_of_pause = self._recorded - int(self._detector.silence_seconds / 2 * RATE)
        if self._on_phrase(self.all_audio()[self._sent : middle_of_pause], self.draft):
            self._sent = middle_of_pause
            self.phrases += 1
            self._detector.start_phrase()
            self.draft = None

    def _note_failure(self, code: int) -> None:
        if code in (0, -signal.SIGTERM) or self._chunks:
            return
        message = self._process.stderr.read().decode(errors="replace").strip()
        self.error = message or tr("pw-record ended with code {code}", code=code)


def microphones() -> list[tuple[str, str]]:
    try:
        dump = subprocess.run(["pw-dump"], capture_output=True, timeout=5).stdout
        nodes = json.loads(dump)
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return []
    properties = [(node.get("info") or {}).get("props") or {} for node in nodes if isinstance(node, dict)]
    return [
        (node["node.name"], node.get("node.description") or node["node.name"])
        for node in properties
        if node.get("media.class") in ("Audio/Source", "Audio/Source/Virtual") and node.get("node.name")
    ]


def _pipewire_command(source: str) -> list[str]:
    return [
        *("pw-record", "--rate", str(RATE), "--channels", "1", "--format", "f32", "--raw"),
        *("--latency", "20ms", "--media-role", "Communication"),
        *(("--target", source) if source else ()),
        "-",
    ]


def _perceived_level(loudness: float) -> float:
    decibels = 20 * math.log10(loudness + 1e-9)
    return max(0.0, min(1.0, (decibels + 55) / 40))
