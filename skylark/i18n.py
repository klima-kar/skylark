import os
import re
import struct
from pathlib import Path
from typing import Any

from skylark import languages

_current = languages.SOURCE


class Text(str):
    source: str
    values: dict[str, Any]

    def __new__(cls, source: str, values: dict[str, Any], language: str) -> "Text":
        translated = languages.messages(language).get(source, source)
        if values:
            translated = translated.format(**{name: into(value, language) for name, value in values.items()})
        text = super().__new__(cls, translated)
        text.source, text.values = source, values
        return text

    def __deepcopy__(self, _memo: dict) -> "Text":
        return self


def tr(text: str, /, **values: Any) -> Text:
    return Text(text, values, _current)


def tr_in(language: str, text: str, /, **values: Any) -> Text:
    return Text(text, values, language)


def into(value: Any, language: str) -> Any:
    return Text(value.source, value.values, language) if isinstance(value, Text) else value


def use(language: str) -> None:
    global _current
    _current = language if language in languages.available() else system_language()


def current() -> str:
    return _current


def number(value: float, digits: int = 1, language: str = "") -> str:
    text = f"{value:.{digits}f}"
    return text if (language or _current) == "en" else text.replace(".", ",")


def system_language() -> str:
    code = re.split(r"[_.@-]", _system_locale())[0].lower()
    return code if code in languages.available() else languages.SOURCE


def _system_locale() -> str:
    locale = next(
        (os.environ[name] for name in ("LC_ALL", "LC_MESSAGES", "LANG") if os.environ.get(name)), ""
    )
    if locale and not re.match(r"C\b|POSIX", locale):
        return os.environ.get("LANGUAGE", "").split(":")[0] or locale
    config = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    return (
        locale
        or _shell_variable(config / "plasma-localerc", "LANG")
        or _shell_variable(Path("/etc/locale.conf"), "LANG")
        or languages.SOURCE
    )


def _shell_variable(path: Path, name: str) -> str:
    try:
        found = re.search(rf'(?m)^{name}="?([^"\n]*)', path.read_text(encoding="utf-8"))
    except OSError:
        return ""
    return found[1] if found else ""


_QM_MAGIC = bytes.fromhex("3cb86418caef9c95cd211cbf60a1bddd")
_QM_HASHES, _QM_MESSAGES = 0x42, 0x69
_QM_TRANSLATION, _QM_SOURCE_TEXT, _QM_END = 3, 6, b"\1"


def compiled_for_qt(language: str) -> bytes:
    messages, index = b"", []
    for source, translation in languages.messages(language).items():
        key, text = source.encode(), translation.encode("utf-16-be")
        index.append((_elf_hash(key), len(messages)))
        messages += _tagged(_QM_TRANSLATION, text) + _tagged(_QM_SOURCE_TEXT, key) + _QM_END
    hashes = b"".join(struct.pack(">II", *entry) for entry in sorted(index))
    return _QM_MAGIC + _tagged(_QM_HASHES, hashes) + _tagged(_QM_MESSAGES, messages)


def _tagged(tag: int, content: bytes) -> bytes:
    return struct.pack(">BI", tag, len(content)) + content


def _elf_hash(text: bytes) -> int:
    value = 0
    for byte in text:
        value = (value << 4) + byte
        high = value & 0xF0000000
        value = (value ^ high >> 24) & 0x0FFFFFFF
    return value or 1
