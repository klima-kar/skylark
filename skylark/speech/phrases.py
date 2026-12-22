from collections import deque

import numpy as np

_SHORTEST_PHRASE_SECONDS = 0.75
_LONG_PHRASE_SECONDS = 25.0
_LONGEST_PHRASE_SECONDS = 29.0
_PAUSE_IN_A_LONG_PHRASE_SECONDS = 0.25
_LULL_SECONDS = 0.12
_LAST_LULL_SECONDS = 0.04

_NOISE_MEMORY_CHUNKS = 200
_NOISE_KNOWN_AFTER_CHUNKS = 10
_NOISE_PERCENTILE = 15
_ASSUMED_NOISE = 0.002
_SPEECH_OVER_NOISE = 3.5
_QUIETEST_SPEECH = 0.004


class PhraseDetector:
    def __init__(self, pause_seconds: float) -> None:
        self.pause_seconds = pause_seconds
        self.silence_seconds = 0.0
        self.about_to_end = False
        self._speech_seconds = 0.0
        self._loudness: deque[float] = deque(maxlen=_NOISE_MEMORY_CHUNKS)

    @property
    def in_lull(self) -> bool:
        lull = _LAST_LULL_SECONDS if self.about_to_end else _LULL_SECONDS
        return self._speech_seconds > 0 and self.silence_seconds >= lull

    def hear(self, loudness: float, seconds: float) -> None:
        self._loudness.append(loudness)
        if loudness > max(self._noise() * _SPEECH_OVER_NOISE, _QUIETEST_SPEECH):
            self._speech_seconds += seconds
            self.silence_seconds = 0.0
        else:
            self.silence_seconds += seconds

    def phrase_ended(self, phrase_seconds: float) -> bool:
        if self._speech_seconds < _SHORTEST_PHRASE_SECONDS:
            return False
        is_long = phrase_seconds >= _LONG_PHRASE_SECONDS
        pause = _PAUSE_IN_A_LONG_PHRASE_SECONDS if is_long else self.pause_seconds
        return self.silence_seconds >= pause or phrase_seconds > _LONGEST_PHRASE_SECONDS

    def start_phrase(self) -> None:
        self._speech_seconds = 0.0

    def _noise(self) -> float:
        if len(self._loudness) <= _NOISE_KNOWN_AFTER_CHUNKS:
            return _ASSUMED_NOISE
        return float(np.percentile(self._loudness, _NOISE_PERCENTILE))
