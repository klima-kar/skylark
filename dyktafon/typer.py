"""Types text at the cursor through a virtual keyboard (uinput), in the Polish (programmer) layout.

Wayland lets no client type into another window, so the text goes in as key presses from a
uinput device; KWin gives it the session's layout (pl), so Polish letters are AltGr + letter.
It works everywhere a keyboard does, terminals included. Characters the layout lacks are
replaced by their nearest ASCII form („” -> ", … -> ...) or skipped.
"""

from __future__ import annotations

import threading
import time
import unicodedata

from evdev import UInput, ecodes as e

# US base layout: char -> (key, shift)
_BASE: dict[str, tuple[int, bool]] = {}
for c in "abcdefghijklmnopqrstuvwxyz":
    _BASE[c] = (getattr(e, f"KEY_{c.upper()}"), False)
    _BASE[c.upper()] = (getattr(e, f"KEY_{c.upper()}"), True)
for c, k in zip("1234567890", "1234567890"):
    _BASE[c] = (getattr(e, f"KEY_{k}"), False)
for c, k in zip("!@#$%^&*()", "1234567890"):
    _BASE[c] = (getattr(e, f"KEY_{k}"), True)
for plain, shifted, key in (
    ("-", "_", e.KEY_MINUS), ("=", "+", e.KEY_EQUAL), ("[", "{", e.KEY_LEFTBRACE),
    ("]", "}", e.KEY_RIGHTBRACE), ("\\", "|", e.KEY_BACKSLASH), (";", ":", e.KEY_SEMICOLON),
    ("'", '"', e.KEY_APOSTROPHE), (",", "<", e.KEY_COMMA), (".", ">", e.KEY_DOT),
    ("/", "?", e.KEY_SLASH), ("`", "~", e.KEY_GRAVE),
):
    _BASE[plain] = (key, False)
    _BASE[shifted] = (key, True)
_BASE[" "] = (e.KEY_SPACE, False)

# Polish programmer layout: AltGr + letter
_ALTGR = {"ą": "a", "ć": "c", "ę": "e", "ł": "l", "ń": "n", "ó": "o", "ś": "s", "ź": "x", "ż": "z"}
KEYMAP: dict[str, tuple[int, bool, bool]] = {c: (k, s, False) for c, (k, s) in _BASE.items()}
for pl, base in _ALTGR.items():
    key = getattr(e, f"KEY_{base.upper()}")
    KEYMAP[pl] = (key, False, True)
    KEYMAP[pl.upper()] = (key, True, True)

_REPLACE = {
    "„": '"', "”": '"', "“": '"', "«": '"', "»": '"', "‘": "'", "’": "'", "‚": "'",
    "–": "-", "—": "-", "−": "-", "…": "...", "\u00a0": " ", "\u202f": " ", "\t": " ",
    "\n": " ", "\r": " ",
}


def to_typeable(text: str) -> str:
    out = []
    for ch in text:
        ch = _REPLACE.get(ch, ch)
        if all(c in KEYMAP for c in ch):
            out.append(ch)
            continue
        folded = "".join(c for c in unicodedata.normalize("NFKD", ch) if not unicodedata.combining(c))
        out.append("".join(c for c in folded if c in KEYMAP))
    return "".join(out)


class Typer:
    def __init__(self) -> None:
        self._ui: UInput | None = None
        self._ready = threading.Event()
        self.error: str | None = None
        self._lock = threading.Lock()
        self._cancel = threading.Event()
        # WHY: UInput() looks for its new node in /dev/input, which takes ~2 s: not on the startup path.
        threading.Thread(target=self._create, daemon=True, name="uinput").start()

    def _create(self) -> None:
        keys = {k for k, _, _ in KEYMAP.values()} | {e.KEY_LEFTSHIFT, e.KEY_RIGHTALT}
        try:
            self._ui = UInput({e.EV_KEY: sorted(keys)}, name="dyktafon-keyboard")
        except OSError as ex:
            self.error = f"brak dostępu do /dev/uinput: {ex}"
        self._ready.set()

    def cancel(self) -> None:
        self._cancel.set()

    def _tap(self, key: int, shift: bool, altgr: bool, delay: float) -> None:
        ui = self._ui
        assert ui is not None
        if shift:
            ui.write(e.EV_KEY, e.KEY_LEFTSHIFT, 1)
        if altgr:
            ui.write(e.EV_KEY, e.KEY_RIGHTALT, 1)
        ui.write(e.EV_KEY, key, 1)
        ui.syn()
        ui.write(e.EV_KEY, key, 0)
        if altgr:
            ui.write(e.EV_KEY, e.KEY_RIGHTALT, 0)
        if shift:
            ui.write(e.EV_KEY, e.KEY_LEFTSHIFT, 0)
        ui.syn()
        time.sleep(delay)

    def type(self, text: str, delay_ms: float = 0.8) -> bool:
        """Type ``text``; False when cancelled half-way."""
        delay = max(delay_ms, 0.3) / 1000
        self._ready.wait(10)
        if self._ui is None:
            raise OSError(self.error or "wirtualna klawiatura niegotowa")
        with self._lock:
            self._cancel.clear()
            for ch in to_typeable(text):
                if self._cancel.is_set():
                    return False
                key, shift, altgr = KEYMAP[ch]
                self._tap(key, shift, altgr, delay)
        return True

    def close(self) -> None:
        if self._ui is not None:
            self._ui.close()
