import wave
from datetime import datetime

import numpy as np

from skylark import paths
from skylark.speech.recorder import RATE

_SAMPLE_TYPES = {1: np.uint8, 2: np.int16, 4: np.int32}


def save(audio: np.ndarray, keep: int) -> str | None:
    if keep <= 0:
        return None
    name = f"{datetime.now():%Y%m%d-%H%M%S}.wav"
    try:
        paths.CLIPS_DIR.mkdir(parents=True, exist_ok=True)
        with wave.open(str(paths.CLIPS_DIR / name), "wb") as clip:
            clip.setnchannels(1)
            clip.setsampwidth(2)
            clip.setframerate(RATE)
            clip.writeframes((np.clip(audio, -1, 1) * 32767).astype(np.int16).tobytes())
        for old in sorted(paths.CLIPS_DIR.glob("*.wav"))[:-keep]:
            old.unlink(missing_ok=True)
    except OSError:
        return None
    return name


def load(path: str) -> np.ndarray:
    if path.endswith(".f32"):
        return np.fromfile(path, dtype=np.float32)
    with wave.open(path) as clip:
        width, rate, channels = clip.getsampwidth(), clip.getframerate(), clip.getnchannels()
        samples = np.frombuffer(clip.readframes(clip.getnframes()), dtype=_SAMPLE_TYPES[width])
    mono = _normalized(samples.astype(np.float32), width).reshape(-1, channels).mean(axis=1)
    return _resampled(mono, rate).astype(np.float32)


def _normalized(samples: np.ndarray, width: int) -> np.ndarray:
    unsigned = width == 1
    return (samples - 128) / 128 if unsigned else samples / float(2 ** (8 * width - 1))


def _resampled(audio: np.ndarray, rate: int) -> np.ndarray:
    if rate == RATE:
        return audio
    count = int(len(audio) * RATE / rate)
    return np.interp(np.linspace(0, len(audio) - 1, count), np.arange(len(audio)), audio)
