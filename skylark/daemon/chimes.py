from collections.abc import Callable
from pathlib import Path

from skylark import paths
from skylark.config import Config
from skylark.speech.sounds import Sounds


class Chimes:
    def __init__(self, settings: Config, make_sounds: Callable[[Path, float], Sounds]) -> None:
        self._settings = settings
        self._make_sounds = make_sounds
        self.tune()

    def tune(self) -> None:
        self._sounds = self._make_sounds(paths.STATE_DIR / "sounds", self._settings.sound_volume)

    def play(self, name: str) -> None:
        if self._settings.sounds:
            self._sounds.play(name)

    def play_sample(self) -> None:
        self._sounds.play("start")
