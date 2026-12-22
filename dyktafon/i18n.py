"""Languages of the program's own texts.

The English text in the code is the key; locale/<code>.json holds its translation. A new language is one
more file there with a "language" entry (its own name). Texts meant for the assistant's model stay English.
"""

from __future__ import annotations

import functools
import json
import os
import re
import struct
from pathlib import Path

LOCALE = Path(__file__).with_name("locale")
_now = "en"


@functools.cache
def catalogue(language: str) -> dict[str, str]:
    path = LOCALE / f"{language}.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def qm(language: str) -> bytes:
    """The catalogue as a compiled Qt translation, for qsTr() in the window.

    WHY not a QTranslator in Python: Qt asks for texts from its own threads too, and that one would wait for
    Python's lock while the main thread, which holds it, waits for that thread.
    """
    def hashed(source: bytes) -> int:  # Qt's elfHash
        h = 0
        for byte in source:
            h = (h << 4) + byte
            if high := h & 0xF0000000:
                h ^= high >> 24
            h &= 0x0FFFFFFF
        return h or 1

    messages, hashes = b"", []
    for source, text in catalogue(language).items():
        key, said = source.encode(), text.encode("utf-16-be")
        hashes.append((hashed(key), len(messages)))
        messages += struct.pack(">BI", 3, len(said)) + said + struct.pack(">BI", 6, len(key)) + key + b"\1"
    table = b"".join(struct.pack(">II", *h) for h in sorted(hashes))
    return (bytes.fromhex("3cb86418caef9c95cd211cbf60a1bddd")
            + struct.pack(">BI", 0x42, len(table)) + table + struct.pack(">BI", 0x69, len(messages)) + messages)


def languages() -> dict[str, str]:
    """The languages the program speaks: code -> its own name."""
    return {"en": "English", **{p.stem: catalogue(p.stem)["language"] for p in sorted(LOCALE.glob("*.json"))}}


def _setting(path: Path, key: str) -> str:
    try:
        found = re.search(rf'(?m)^{key}="?([^"\n]*)', path.read_text(encoding="utf-8"))
    except OSError:
        return ""
    return found[1] if found else ""


def system() -> str:
    """The system's language if the program speaks it, else English."""
    wanted = [os.environ.get(k, "").split(":")[0] for k in ("LC_ALL", "LC_MESSAGES", "LANG")]
    # gettext reads LANGUAGE first, unless the locale is C.
    if (locale := next((w for w in wanted if w), "")) and not re.match(r"C\b|POSIX", locale):
        wanted.insert(0, os.environ.get("LANGUAGE", "").split(":")[0])
    # A service or a remote shell may start without them: ask Plasma, then the system.
    conf = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))
    wanted += [_setting(conf / "plasma-localerc", "LANG"), _setting(Path("/etc/locale.conf"), "LANG")]
    code = re.split(r"[_.@-]", next((w for w in wanted if w), "en"))[0].lower()
    return code if code in languages() else "en"


def use(language: str) -> str:
    """Switch to a language ("auto" = the system's); what is used from now on."""
    global _now
    _now = language if language in languages() else system()
    return _now


def current() -> str:
    return _now


class Text(str):
    """A translated text that remembers where it came from, so that it can be said in another language."""

    source: str
    values: dict

    def __new__(cls, source: str, values: dict, language: str) -> "Text":
        out = catalogue(language).get(source, source)
        self = super().__new__(cls, out.format(**{k: into(v, language) for k, v in values.items()}) if values else out)
        self.source, self.values = source, values
        return self

    def __deepcopy__(self, _memo) -> "Text":  # dataclasses.asdict copies; it never changes
        return self


def tr(text: str, /, **values) -> Text:
    """``text`` in the program's language, with {placeholders} filled."""
    return Text(text, values, _now)


def tr_in(language: str, text: str, /, **values) -> Text:
    return Text(text, values, language)


def into(text, language: str):
    """A text from ``tr`` in another language (what is said aloud follows the voice); anything else as it is."""
    return Text(text.source, text.values, language) if isinstance(text, Text) else text


def number(value: float, digits: int = 1, language: str = "") -> str:
    """1.5, or 1,5 where the comma is used."""
    text = f"{value:.{digits}f}"
    return text.replace(".", ",") if (language or _now) != "en" else text
