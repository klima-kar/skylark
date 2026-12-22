from pathlib import Path
from typing import Any

Reply = dict[str, Any]

TITLE = "# What the user asked to remember"
_BULLET = "- "


class Memory:
    def __init__(self, path: Path) -> None:
        self.path = path

    def facts(self) -> list[str]:
        return _facts(self._lines())

    def remember(self, text: str) -> Reply:
        fact = _one_line(text)
        if not fact:
            return _failure("empty text")
        lines = self._lines()
        if _BULLET + fact not in lines:
            lines.append(_BULLET + fact)
        return self._saved(lines, removed=[])

    def forget(self, text: str) -> Reply:
        words = _one_line(text).lower()
        if not words:
            return _failure("empty text")
        lines = self._lines()
        removed = [line for line in lines if line.startswith(_BULLET) and words in line.lower()]
        if not removed:
            return _failure(f"that is not in the memory. There is: {'; '.join(_facts(lines))}")
        return self._saved([line for line in lines if line not in removed], _facts(removed))

    def _lines(self) -> list[str]:
        try:
            return self.path.read_text(encoding="utf-8").splitlines()
        except OSError:
            return [TITLE, ""]

    def _saved(self, lines: list[str], removed: list[str]) -> Reply:
        self.path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        return {"ok": True, "removed": removed, "count": len(_facts(lines))}


def _facts(lines: list[str]) -> list[str]:
    return [line.removeprefix(_BULLET) for line in lines if line.startswith(_BULLET)]


def _one_line(text: str) -> str:
    return " ".join(text.split())


def _failure(error: str) -> Reply:
    return {"ok": False, "error": error}
