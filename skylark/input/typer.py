"""Types text at the cursor through a virtual keyboard (uinput).

Wayland lets no client type into another window, so the text goes in as key presses from a uinput
device; KWin gives it the session's layout, and layout.py knows which key writes what there. It works
everywhere a keyboard does, terminals included. Characters the layout lacks are replaced by their
nearest plain form („” -> ", … -> ..., ą -> a) or skipped.
"""

from __future__ import annotations

import threading
import time
import unicodedata

from evdev import UInput, ecodes as e

from skylark.input import layout
from skylark.i18n import tr

_REPLACE = {
    "„": '"', "”": '"', "“": '"', "«": '"', "»": '"', "‘": "'", "’": "'", "‚": "'",
    "–": "-", "—": "-", "−": "-", "…": "...", "\u00a0": " ", "\u202f": " ", "\t": " ",
    "\n": " ", "\r": " ",
}
# Letters that Unicode does not take apart into a plain one and its accent.
_PLAIN = str.maketrans({"ł": "l", "Ł": "L", "ß": "ss", "ø": "o", "Ø": "O", "đ": "d", "Đ": "D", "æ": "ae", "Æ": "AE", "œ": "oe", "Œ": "OE", "ı": "i"})


def to_typeable(text: str, keys: layout.Keys) -> str:
    out = []
    for ch in text:
        ch = _REPLACE.get(ch, ch)
        if all(c in keys for c in ch):
            out.append(ch)
            continue
        folded = "".join(c for c in unicodedata.normalize("NFKD", ch.translate(_PLAIN)) if not unicodedata.combining(c))
        out.append("".join(c for c in folded if c in keys))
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
        try:
            self._ui = UInput({e.EV_KEY: sorted({*layout.KEYS, e.KEY_LEFTSHIFT, e.KEY_RIGHTALT})}, name="skylark-keyboard")
        except OSError as ex:
            self.error = tr("no access to /dev/uinput: {error}", error=ex)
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
            raise OSError(self.error or tr("the virtual keyboard is not ready"))
        with self._lock:
            self._cancel.clear()
            keys = layout.now()  # asked each time: the user may switch layouts
            for ch in to_typeable(text, keys):
                if self._cancel.is_set():
                    return False
                self._tap(*keys[ch], delay)
        return True

    def close(self) -> None:
        if self._ui is not None:
            self._ui.close()
