import time
from collections.abc import Set
from typing import Protocol

from skylark.config import Config
from skylark.input.typer import Typer

LIFTING_ONE_KEY_SECONDS = 0.03
LIFTING_THE_WHOLE_HAND_SECONDS = 0.6
HELD_MODIFIERS_LIMIT_SECONDS = 10
HELD_MODIFIERS_PAUSE_SECONDS = 0.03


class Modifiers(Protocol):
    def held(self) -> Set[str]: ...

    def readable(self) -> bool: ...

    def can_lift(self) -> bool: ...

    def lift(self) -> bool: ...

    def refresh(self) -> object: ...


class TextOutput:
    def __init__(self, settings: Config, typer: Typer, modifiers: Modifiers) -> None:
        self._settings = settings
        self._typer = typer
        self._modifiers = modifiers

    def type(self, text: str, after_shortcut: bool = False) -> None:
        if after_shortcut or (self._modifiers.held() and not self._modifiers.lift()):
            self._wait_until_letters_are_not_commands()
        ending = " " if self._settings.trailing_space else ""
        self._typer.type(text + ending, self._settings.type_delay_ms)

    def cancel(self) -> None:
        self._typer.cancel()

    def _wait_until_letters_are_not_commands(self) -> None:
        can_see_keys = self._modifiers.readable()
        time.sleep(LIFTING_ONE_KEY_SECONDS if can_see_keys else LIFTING_THE_WHOLE_HAND_SECONDS)
        deadline = time.monotonic() + HELD_MODIFIERS_LIMIT_SECONDS
        while time.monotonic() < deadline and self._modifiers.held():
            time.sleep(HELD_MODIFIERS_PAUSE_SECONDS)
