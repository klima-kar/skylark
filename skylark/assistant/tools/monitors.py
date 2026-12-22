import threading
from dataclasses import dataclass

from skylark.assistant.tools.exchange import ToolError, ask


@dataclass(frozen=True)
class Screen:
    connector: str
    width: int
    height: int


_screens: dict[str, Screen] = {}
_lock = threading.Lock()


def refresh() -> None:
    reply = ask({"cmd": "monitors"})
    found = {
        monitor["alias"]: Screen(monitor["name"], int(monitor["width"]), int(monitor["height"]))
        for monitor in reply.get("monitors") or []
    }
    with _lock:
        _screens.clear()
        _screens.update(found)


def aliases() -> list[str]:
    with _lock:
        return list(_screens)


def alias_of(name: str) -> str | None:
    alias = _find(name)
    if alias is None:
        refresh()
        alias = _find(name)
    return alias


def require_inside(monitor: str, x: float, y: float, what: str) -> None:
    with _lock:
        screen = _screens[monitor]
    if not (0 <= x < screen.width and 0 <= y < screen.height):
        size = f"{screen.width}x{screen.height} px"
        raise ToolError(f"{what} ({x}, {y}) is outside the {monitor} screenshot ({size})")


def _find(name: str) -> str | None:
    with _lock:
        return next((alias for alias, screen in _screens.items() if name in (alias, screen.connector)), None)
