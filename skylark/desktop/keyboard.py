import time
from threading import Lock

from evdev import ecodes

from skylark.desktop.devices import VirtualDevice
from skylark.desktop.errors import DeskError
from skylark.i18n import tr
from skylark.input import layout

KEYS = {
    "ctrl": ecodes.KEY_LEFTCTRL,
    "control": ecodes.KEY_LEFTCTRL,
    "alt": ecodes.KEY_LEFTALT,
    "altgr": ecodes.KEY_RIGHTALT,
    "shift": ecodes.KEY_LEFTSHIFT,
    "super": ecodes.KEY_LEFTMETA,
    "meta": ecodes.KEY_LEFTMETA,
    "win": ecodes.KEY_LEFTMETA,
    "return": ecodes.KEY_ENTER,
    "escape": ecodes.KEY_ESC,
    "del": ecodes.KEY_DELETE,
    "plus": ecodes.KEY_EQUAL,
    "printscreen": ecodes.KEY_SYSRQ,
    "menu": ecodes.KEY_COMPOSE,
    "-": ecodes.KEY_MINUS,
    "=": ecodes.KEY_EQUAL,
    ".": ecodes.KEY_DOT,
    ",": ecodes.KEY_COMMA,
    "/": ecodes.KEY_SLASH,
    ";": ecodes.KEY_SEMICOLON,
    "'": ecodes.KEY_APOSTROPHE,
    "[": ecodes.KEY_LEFTBRACE,
    "]": ecodes.KEY_RIGHTBRACE,
    "\\": ecodes.KEY_BACKSLASH,
    "`": ecodes.KEY_GRAVE,
}
SECONDS_BETWEEN_KEYS = 0.008


class Keyboard:
    def __init__(self, device: VirtualDevice, hands_lock: Lock) -> None:
        self._device = device
        self._hands_lock = hands_lock

    def press(self, combo: str) -> None:
        codes = key_codes(combo)
        if not codes:
            raise DeskError("empty shortcut")
        with self._hands_lock:
            for code in codes:
                self._send(code, 1)
            for code in reversed(codes):
                self._send(code, 0)

    def _send(self, code: int, pressed: int) -> None:
        self._device.send((ecodes.EV_KEY, code, pressed))
        time.sleep(SECONDS_BETWEEN_KEYS)


def key_codes(combo: str) -> list[int]:
    if combo.strip() == "+":
        return [ecodes.KEY_EQUAL]
    in_use = layout.now()
    return [key_code(name, in_use) for name in combo.replace(" ", "").split("+") if name]


def key_code(name: str, in_use: layout.Keys | None = None) -> int:
    key = name.strip().lower()
    code = _written_without_modifiers(key, in_use or {}) or KEYS.get(key)
    if code is None:
        code = getattr(ecodes, f"KEY_{key.upper()}", None)
    if not isinstance(code, int):
        raise DeskError(tr("unknown key: {name}", name=name))
    return code


def _written_without_modifiers(character: str, in_use: layout.Keys) -> int | None:
    code, shift, altgr = in_use.get(character, (None, True, True))
    return None if shift or altgr else code
