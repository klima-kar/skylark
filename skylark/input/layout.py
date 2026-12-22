import logging
import re
import subprocess
from functools import lru_cache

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
_KDE_LAYOUTS = (
    "gdbus call --session --dest org.kde.keyboard --object-path /Layouts --method org.kde.KeyboardLayouts"
)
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
    listed = re.findall(r"\('(\w+)', '", _output(f"{_KDE_LAYOUTS}.getLayoutsList", timeout=2))
    if not listed:
        return None
    in_use = re.search(r"uint32 (\d+)", _output(f"{_KDE_LAYOUTS}.getLayout", timeout=2))
    index = min(int(in_use[1]) if in_use else 0, len(listed) - 1)
    variants = _output(_KDE_VARIANTS).strip().split(",")
    return listed[index], variants[index].strip() if index < len(variants) else ""


def _from_the_system() -> tuple[str, str]:
    lines = re.findall(r"X11 (Layout|Variant): (.*)", _output("localectl status"))
    first = {name: value.split(",")[0].strip() for name, value in lines}
    return first.get("Layout") or _FALLBACK, first.get("Variant", "")


def _output(command: str, timeout: float = 3) -> str:
    try:
        return subprocess.run(command.split(), capture_output=True, text=True, timeout=timeout).stdout
    except (OSError, subprocess.TimeoutExpired):
        return ""
