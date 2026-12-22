from typing import Any

from skylark.config import Config
from skylark.daemon.session import ScreenAtCommand

SCREEN_WAIT_SECONDS = 4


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
