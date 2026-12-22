"""Which keys write a character in the session's keyboard layout.

KWin gives the virtual keyboard the layout in use, so the keys have to be looked up in that very one:
KDE says which it is, libxkbcommon what each key writes there.
"""

from __future__ import annotations

import ctypes
import logging
import re
import subprocess
from functools import lru_cache

log = logging.getLogger("dyktafon.layout")

Keys = dict[str, tuple[int, bool, bool]]  # character -> (evdev key, Shift, AltGr)
# evdev keys that write something: the block of letters and digits, and the extra key next to the left Shift.
KEYS = [*range(2, 14), *range(16, 28), *range(30, 42), 43, *range(44, 54), 57, 86]
_RMLVO = ("rules", "model", "layout", "variant", "options")


class _Names(ctypes.Structure):
    _fields_ = [(n, ctypes.c_char_p) for n in _RMLVO]


def current() -> tuple[str, str]:
    """(layout, variant) typed in now, such as ("pl", ""); ("us", "") when nobody knows."""
    def ask(method: str) -> str:
        try:
            return subprocess.run(["gdbus", "call", "--session", "--dest", "org.kde.keyboard", "--object-path", "/Layouts",
                                   "--method", f"org.kde.KeyboardLayouts.{method}"], capture_output=True, text=True, timeout=2).stdout
        except (OSError, subprocess.TimeoutExpired):
            return ""

    # (short name, the name shown, long name): the variant is only in the settings.
    if listed := re.findall(r"\('(\w+)', '", ask("getLayoutsList")):
        now = re.search(r"uint32 (\d+)", ask("getLayout"))
        i = min(int(now[1]) if now else 0, len(listed) - 1)
        return listed[i], _variant(i)
    try:
        said = subprocess.run(["localectl", "status"], capture_output=True, text=True, timeout=3).stdout
    except (OSError, subprocess.TimeoutExpired):
        said = ""
    found = {k: v.split(",")[0].strip() for k, v in re.findall(r"X11 (Layout|Variant): (.*)", said)}
    return found.get("Layout") or "us", found.get("Variant", "")


def _variant(index: int) -> str:
    try:
        said = subprocess.run(["kreadconfig6", "--file", "kxkbrc", "--group", "Layout", "--key", "VariantList"],
                              capture_output=True, text=True, timeout=3).stdout.strip().split(",")
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return said[index].strip() if index < len(said) else ""


@lru_cache(maxsize=8)
def keys(layout: str, variant: str = "") -> Keys:
    """Every character the layout writes with one key (and Shift, AltGr); {} when it cannot be read."""
    try:
        x = ctypes.CDLL("libxkbcommon.so.0")
    except OSError as ex:
        log.warning("libxkbcommon: %s", ex)
        return {}
    for name in ("xkb_context_new", "xkb_keymap_new_from_names", "xkb_state_new"):
        getattr(x, name).restype = ctypes.c_void_p
    ptr, u32 = ctypes.c_void_p, ctypes.c_uint32
    x.xkb_keymap_new_from_names.argtypes = [ptr, ctypes.POINTER(_Names), ctypes.c_int]
    x.xkb_state_new.argtypes = x.xkb_keymap_unref.argtypes = x.xkb_state_unref.argtypes = x.xkb_context_unref.argtypes = [ptr]
    x.xkb_state_update_key.argtypes = [ptr, u32, ctypes.c_int]
    x.xkb_state_key_get_utf32.argtypes = [ptr, u32]
    x.xkb_state_key_get_utf32.restype = u32
    ctx = x.xkb_context_new(0)
    names = _Names(b"evdev", b"pc105", layout.encode(), variant.encode(), b"")
    keymap = x.xkb_keymap_new_from_names(ctx, ctypes.byref(names), 0) if ctx else None
    out: Keys = {}
    if keymap:
        for shift, altgr in ((False, False), (True, False), (False, True), (True, True)):
            state = x.xkb_state_new(keymap)
            for key, held in ((42, shift), (100, altgr)):
                if held:
                    x.xkb_state_update_key(state, key + 8, 1)
            for key in KEYS:
                code = x.xkb_state_key_get_utf32(state, key + 8)
                if code >= 32 and code != 127:
                    out.setdefault(chr(code), (key, shift, altgr))
            x.xkb_state_unref(state)
        x.xkb_keymap_unref(keymap)
    if ctx:
        x.xkb_context_unref(ctx)
    if not out:
        log.warning("layout %s(%s) is unknown to libxkbcommon", layout, variant)
    return out


def now() -> Keys:
    return keys(*current()) or keys("us")
