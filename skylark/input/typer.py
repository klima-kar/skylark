import threading
import time
import unicodedata

from evdev import UInput, ecodes

from skylark.i18n import tr
from skylark.input import layout
from skylark.input.xkb import Press

_PLAIN_PUNCTUATION = {
    **dict.fromkeys("„”“«»", '"'),
    **dict.fromkeys("‘’‚", "'"),
    **dict.fromkeys("–—−", "-"),
    **dict.fromkeys("\u00a0\u202f\t\n\r", " "),
    "…": "...",
}
_LETTERS_UNICODE_KEEPS_WHOLE = str.maketrans(
    {
        "ł": "l",
        "Ł": "L",
        "ß": "ss",
        "ø": "o",
        "Ø": "O",
        "đ": "d",
        "Đ": "D",
        "æ": "ae",
        "Æ": "AE",
        "œ": "oe",
        "Œ": "OE",
        "ı": "i",
    }
)
_SHORTEST_DELAY_MS = 0.3
_CREATION_SECONDS = 10


class Typer:
    def __init__(self) -> None:
        self.error: str | None = None
        self._device: UInput | None = None
        self._created = threading.Event()
        self._cancelled = threading.Event()
        self._typing = threading.Lock()
        threading.Thread(target=self._create_slowly, daemon=True, name="uinput").start()

    def type(self, text: str, delay_ms: float = 0.8) -> bool:
        delay = max(delay_ms, _SHORTEST_DELAY_MS) / 1000
        device = self._ready_device()
        with self._typing:
            self._cancelled.clear()
            keys = layout.now()
            for character in to_typeable(text, keys):
                if self._cancelled.is_set():
                    return False
                _tap(device, keys[character])
                time.sleep(delay)
        return True

    def cancel(self) -> None:
        self._cancelled.set()

    def close(self) -> None:
        if self._device is not None:
            self._device.close()

    def _create_slowly(self) -> None:
        keys = sorted({*layout.KEYS, ecodes.KEY_LEFTSHIFT, ecodes.KEY_RIGHTALT})
        try:
            self._device = UInput({ecodes.EV_KEY: keys}, name="skylark-keyboard")
        except OSError as error:
            self.error = tr("no access to /dev/uinput: {error}", error=error)
        self._created.set()

    def _ready_device(self) -> UInput:
        self._created.wait(_CREATION_SECONDS)
        if self._device is None:
            raise OSError(self.error or tr("the virtual keyboard is not ready"))
        return self._device


def to_typeable(text: str, keys: layout.Keys) -> str:
    return "".join(_typeable(_PLAIN_PUNCTUATION.get(character, character), keys) for character in text)


def _typeable(characters: str, keys: layout.Keys) -> str:
    if all(character in keys for character in characters):
        return characters
    decomposed = unicodedata.normalize("NFKD", characters.translate(_LETTERS_UNICODE_KEEPS_WHOLE))
    return "".join(
        character for character in decomposed if character in keys and not unicodedata.combining(character)
    )


def _tap(device: UInput, press: Press) -> None:
    modifiers = [
        key for key, held in ((ecodes.KEY_LEFTSHIFT, press.shift), (ecodes.KEY_RIGHTALT, press.altgr)) if held
    ]
    for key in [*modifiers, press.key]:
        device.write(ecodes.EV_KEY, key, 1)
    device.syn()
    for key in [press.key, *reversed(modifiers)]:
        device.write(ecodes.EV_KEY, key, 0)
    device.syn()
