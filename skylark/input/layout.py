import logging
import os
import re
import subprocess
from functools import lru_cache
from pathlib import Path
from typing import Any

from evdev import ecodes

from skylark.input import xkb

type Keys = dict[str, xkb.Press]

log = logging.getLogger("skylark.layout")

KEYS = [
    *range(ecodes.KEY_1, ecodes.KEY_BACKSPACE),
    *range(ecodes.KEY_Q, ecodes.KEY_ENTER),
    *range(ecodes.KEY_A, ecodes.KEY_LEFTSHIFT),
    ecodes.KEY_BACKSLASH,
    *range(ecodes.KEY_Z, ecodes.KEY_RIGHTSHIFT),
    ecodes.KEY_SPACE,
    ecodes.KEY_102ND,
]
_FALLBACK = "us"
_KDE_TIMEOUT_MS = 2000
_KDE_VARIANTS = "kreadconfig6 --file kxkbrc --group Layout --key VariantList"


def now() -> Keys:
    return keys(*current()) or keys(_FALLBACK)


def current() -> tuple[str, str]:
    return _from_kde() or _from_the_system()


@lru_cache(maxsize=8)
def keys(layout: str, variant: str = "") -> Keys:
    written = xkb.characters(layout, variant, KEYS)
    if not written:
        log.warning("layout %s(%s) is unknown to libxkbcommon", layout, variant)
    return written


def _from_kde() -> tuple[str, str] | None:
    listed = [name for name, *_ in _ask_kde("getLayoutsList", []) if re.fullmatch(r"\w+", name)]
    if not listed:
        return None
    index = min(_ask_kde("getLayout", 0), len(listed) - 1)
    variants = _variants()
    return listed[index], variants[index].strip() if index < len(variants) else ""


def _ask_kde(method: str, otherwise: Any) -> Any:
    from PyQt6.QtDBus import QDBusConnection, QDBusMessage

    message = QDBusMessage.createMethodCall("org.kde.keyboard", "/Layouts", "org.kde.KeyboardLayouts", method)
    reply = QDBusConnection.sessionBus().call(message, timeout=_KDE_TIMEOUT_MS)
    answers = reply.arguments() if reply.type() == QDBusMessage.MessageType.ReplyMessage else []
    return answers[0] if answers else otherwise


def _variants() -> list[str]:
    home = os.environ.get("XDG_CONFIG_HOME", "")
    if not Path(home).is_absolute():
        home = str(Path.home() / ".config")
    shared = (os.environ.get("XDG_CONFIG_DIRS") or "/etc/xdg").split(":")
    try:
        files = tuple(_stamp(Path(folder, "kxkbrc")) for folder in [home, *shared])
        written = _ask_kreadconfig(files)
    except (OSError, subprocess.SubprocessError):
        written = ""
    return written.strip().split(",")


@lru_cache(maxsize=1)
def _ask_kreadconfig(_until_these_change: tuple[tuple[int, ...] | None, ...]) -> str:
    return subprocess.run(_KDE_VARIANTS.split(), capture_output=True, text=True, timeout=3, check=True).stdout


def _stamp(path: Path) -> tuple[int, ...] | None:
    try:
        found = path.stat()
    except OSError:
        return None
    return found.st_ino, found.st_size, found.st_mtime_ns, found.st_ctime_ns


def _from_the_system() -> tuple[str, str]:
    lines = re.findall(r"X11 (Layout|Variant): (.*)", _output("localectl status"))
    first = {name: value.split(",")[0].strip() for name, value in lines}
    return first.get("Layout") or _FALLBACK, first.get("Variant", "")


def _output(command: str) -> str:
    try:
        return subprocess.run(command.split(), capture_output=True, text=True, timeout=3).stdout
    except (OSError, subprocess.TimeoutExpired):
        return ""
