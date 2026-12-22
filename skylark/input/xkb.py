import ctypes
import logging
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from ctypes import POINTER, byref, c_char_p, c_int, c_uint32, c_void_p
from typing import NamedTuple

from evdev import ecodes

log = logging.getLogger("skylark.layout")

_LIBRARY = "libxkbcommon.so.0"
_FROM_EVDEV_TO_XKB = 8
_PRESSED = 1
_SPACE, _DELETE = 32, 127
_MODIFIERS = ((False, False), (True, False), (False, True), (True, True))


class Press(NamedTuple):
    key: int
    shift: bool
    altgr: bool


class _Names(ctypes.Structure):
    _fields_ = [(name, c_char_p) for name in ("rules", "model", "layout", "variant", "options")]


def characters(layout: str, variant: str, keys: Iterable[int]) -> dict[str, Press]:
    try:
        library = _library()
    except OSError as error:
        log.warning("libxkbcommon: %s", error)
        return {}
    with _keymap(library, layout, variant) as keymap:
        return _written(library, keymap, list(keys)) if keymap else {}


def _library() -> ctypes.CDLL:
    library = ctypes.CDLL(_LIBRARY)
    signatures = {
        "xkb_context_new": (c_void_p, [c_int]),
        "xkb_context_unref": (None, [c_void_p]),
        "xkb_keymap_new_from_names": (c_void_p, [c_void_p, POINTER(_Names), c_int]),
        "xkb_keymap_unref": (None, [c_void_p]),
        "xkb_state_new": (c_void_p, [c_void_p]),
        "xkb_state_unref": (None, [c_void_p]),
        "xkb_state_update_key": (c_int, [c_void_p, c_uint32, c_int]),
        "xkb_state_key_get_utf32": (c_uint32, [c_void_p, c_uint32]),
    }
    for name, (result, arguments) in signatures.items():
        function = getattr(library, name)
        function.restype, function.argtypes = result, arguments
    return library


@contextmanager
def _keymap(library: ctypes.CDLL, layout: str, variant: str) -> Iterator[int | None]:
    context = library.xkb_context_new(0)
    names = _Names(b"evdev", b"pc105", layout.encode(), variant.encode(), b"")
    keymap = library.xkb_keymap_new_from_names(context, byref(names), 0) if context else None
    try:
        yield keymap
    finally:
        if keymap:
            library.xkb_keymap_unref(keymap)
        if context:
            library.xkb_context_unref(context)


def _written(library: ctypes.CDLL, keymap: int, keys: list[int]) -> dict[str, Press]:
    presses: dict[str, Press] = {}
    for shift, altgr in _MODIFIERS:
        with _state(library, keymap, shift, altgr) as state:
            for key in keys:
                code = library.xkb_state_key_get_utf32(state, key + _FROM_EVDEV_TO_XKB)
                if code >= _SPACE and code != _DELETE:
                    presses.setdefault(chr(code), Press(key, shift, altgr))
    return presses


@contextmanager
def _state(library: ctypes.CDLL, keymap: int, shift: bool, altgr: bool) -> Iterator[int]:
    state = library.xkb_state_new(keymap)
    for key, held in ((ecodes.KEY_LEFTSHIFT, shift), (ecodes.KEY_RIGHTALT, altgr)):
        if held:
            library.xkb_state_update_key(state, key + _FROM_EVDEV_TO_XKB, _PRESSED)
    try:
        yield state
    finally:
        library.xkb_state_unref(state)
