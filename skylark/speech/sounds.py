import shutil
import subprocess
import wave
from dataclasses import dataclass
from pathlib import Path

import numpy as np

_RATE = 48000
_NOTE_SECONDS = 0.35
_ATTACK_SECONDS = 0.004
_DECAY_SECONDS = 0.07
_OCTAVE_LOUDNESS = 0.12
_OCTAVE_DECAY_SECONDS = 0.02
_FADE_OUT_SECONDS = 0.02
_HEADROOM = 0.5
_TIMBRE = "v2"

_G4, _C5, _E5, _G5, _B5, _C6, _E6, _G6 = 392, 523, 659, 784, 988, 1046, 1318, 1568


@dataclass(frozen=True)
class _Note:
    frequency: float
    start: float
    loudness: float


_FIGURES = {
    "start": [_Note(_G5, 0.0, 0.8), _Note(_C6, 0.05, 0.6)],
    "stop": [_Note(_C6, 0.0, 0.6), _Note(_G5, 0.05, 0.5)],
    "cancel": [_Note(_E5, 0.0, 0.5)],
    "error": [_Note(_C5, 0.0, 0.7), _Note(_G4, 0.09, 0.7)],
    "assistant": [_Note(_G5, 0.0, 0.7), _Note(_B5, 0.05, 0.6), _Note(_E6, 0.10, 0.5)],
    "assistant_continue": [_Note(_G5, 0.0, 0.7), _Note(_B5, 0.05, 0.6)],
    "sent": [_Note(_E6, 0.0, 0.5), _Note(_G6, 0.06, 0.4)],
}


class Sounds:
    def __init__(self, folder: Path, volume: float) -> None:
        folder.mkdir(parents=True, exist_ok=True)
        self._player = shutil.which("pw-play")
        self._files = {name: folder / f"{name}-{_TIMBRE}-{round(volume * 100)}.wav" for name in _FIGURES}
        for name, path in self._files.items():
            if not path.exists():
                _write_wave(path, _marimba(_FIGURES[name], volume))

    def play(self, name: str) -> None:
        if self._player:
            subprocess.Popen(
                [self._player, "--media-role", "Notification", str(self._files[name])],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )


def _marimba(notes: list[_Note], volume: float) -> np.ndarray:
    note_samples = int(_RATE * _NOTE_SECONDS)
    last_start = max(note.start for note in notes)
    sound = np.zeros(int(_RATE * last_start) + note_samples + 1)
    for note in notes:
        start = int(_RATE * note.start)
        sound[start : start + note_samples] += _struck_bar(note.frequency, note_samples) * note.loudness
    loudest = max(1.0, float(np.abs(sound).max()))
    return sound * (volume * _HEADROOM / loudest) * _fade_out(sound.size)


def _struck_bar(frequency: float, samples: int) -> np.ndarray:
    seconds = np.arange(samples) / _RATE
    envelope = np.minimum(1.0, seconds / _ATTACK_SECONDS) * np.exp(-seconds / _DECAY_SECONDS)
    tone = np.sin(2 * np.pi * frequency * seconds)
    octave = np.sin(4 * np.pi * frequency * seconds) * np.exp(-seconds / _OCTAVE_DECAY_SECONDS)
    return (tone + _OCTAVE_LOUDNESS * octave) * envelope


def _fade_out(samples: int) -> np.ndarray:
    return np.minimum(1.0, (samples - np.arange(samples)) / (_RATE * _FADE_OUT_SECONDS))


def _write_wave(path: Path, sound: np.ndarray) -> None:
    with wave.open(str(path), "wb") as file:
        file.setnchannels(1)
        file.setsampwidth(2)
        file.setframerate(_RATE)
        file.writeframes((sound * 32767).astype("<i2").tobytes())
