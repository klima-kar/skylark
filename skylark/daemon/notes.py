import time
from collections import deque
from typing import Any

from skylark.config import Config
from skylark.daemon.session import ScreenAtCommand

REMEMBERED_DEEDS = 6
DEED_MATTERS_SECONDS = 600
SCREEN_WAIT_SECONDS = 4


class Deeds:
    def __init__(self) -> None:
        self._done: deque[tuple[float, str]] = deque(maxlen=REMEMBERED_DEEDS)

    def add(self, deed: str) -> None:
        self._done.append((time.monotonic(), deed))

    def note(self) -> str:
        oldest = time.monotonic() - DEED_MATTERS_SECONDS
        recent = [deed for at, deed in self._done if at > oldest]
        self._done.clear()
        if not recent:
            return ""
        return _note(
            f"a moment ago, on spoken commands, this was already done without you: {'; '.join(recent)}"
        )


def screen_note(screen: ScreenAtCommand | None) -> str:
    taken = screen.wait(SCREEN_WAIT_SECONDS) if screen else None
    if not taken or not taken.get("shots"):
        return ""
    shot = taken["shots"][0]
    pointer = _pointer(taken.get("cursor"), shot["monitor"])
    return _note(
        f"the user's screen at the moment of the command, monitor {shot['monitor']}: "
        f"{shot['path']} ({shot['width']}x{shot['height']}{pointer}). "
        "Look at it (Read) only if the command is about what is on it."
    )


def voice_note(settings: Config) -> str:
    voice = settings.voice_language
    if not settings.tts_enabled or voice == settings.user_language:
        return ""
    return _note(f"the voice reads only this language: {voice}. Word what you pass to `speak` in it.")


def _pointer(cursor: dict[str, Any] | None, monitor: str) -> str:
    if not cursor or cursor.get("monitor") != monitor:
        return ""
    return f"; pointer: x={cursor['x']}, y={cursor['y']}"


def _note(text: str) -> str:
    return f"\n\n[skylark: {text}]"
