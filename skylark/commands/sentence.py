import re
from dataclasses import dataclass
from functools import cache
from typing import Self

from skylark import languages
from skylark.matching import fold

_WITH_MEANING = re.compile(r"[^\W_]|[%+]")
_UNREADABLE = "?"


@dataclass(frozen=True)
class Sentence:
    said: tuple[str, ...]
    folded: tuple[str, ...]

    @classmethod
    def of(cls, text: str) -> Self:
        said = tuple(word for word in re.split(r"[^\w%+]+", text) if _WITH_MEANING.search(word))
        folded = (re.sub(r"[^a-z0-9%+]", "", fold(word)) for word in said)
        return cls(said, tuple(word or _UNREADABLE for word in folded))

    def __str__(self) -> str:
        return " ".join(self.folded)

    def without_fillers(self, at_the_end: bool = True) -> Self:
        start, end = 0, len(self.folded)
        while start < end and self.folded[start] in _fillers():
            start += 1
        while at_the_end and end > start and self.folded[end - 1] in _fillers():
            end -= 1
        return type(self)(self.said[start:end], self.folded[start:end])

    def as_said(self, start: int, end: int) -> str:
        text = str(self)
        first = text.count(" ", 0, start)
        return " ".join(self.said[first : first + text.count(" ", start, end) + 1])


@cache
def _fillers() -> frozenset[str]:
    vocabularies = languages.every("commands").values()
    return frozenset(fold(word) for vocabulary in vocabularies for word in vocabulary["fillers"])
