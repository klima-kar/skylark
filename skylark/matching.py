"""Finding things by a spoken name: windows, applications, web pages.

Names come from speech recognition, so matching ignores case and diacritics, accepts word
beginnings and inflected endings, and forgives a small misspelling.
"""

from __future__ import annotations

import re
import unicodedata
from difflib import SequenceMatcher


def fold(text: str) -> str:
    text = unicodedata.normalize("NFKD", (text or "").lower().replace("ł", "l"))
    return "".join(c for c in text if not unicodedata.combining(c))


def words(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", fold(text))


class Text:
    """A text prepared once for many searches."""

    __slots__ = ("words", "joined")

    def __init__(self, text: str) -> None:
        self.words = words(text)
        self.joined = "".join(self.words)


def _word(token: str, text: Text, fuzzy: bool) -> float:
    if token in text.words:
        return 1.0
    if len(token) < 2:
        return 0.0
    if any(w.startswith(token) for w in text.words):
        return 0.85
    if len(token) >= 5 and any(w.startswith(token[:-2]) for w in text.words):
        return 0.65  # an inflected ending
    if len(token) >= 3 and any(token in w for w in text.words):
        return 0.6
    if len(token) >= 7 and token in text.joined:  # "homeassistant" in "Home Assistant"
        return 0.85
    if fuzzy and len(token) >= 5 and any(
            abs(len(w) - len(token)) <= 2 and SequenceMatcher(None, token, w).ratio() >= 0.8 for w in text.words):
        return 0.6
    return 0.0


def score(query: str, text: str | Text, fuzzy: bool = True) -> float:
    """How well ``text`` answers the spoken ``query``: 0 (no) to 1 (all of its words are there).
    ``fuzzy`` also accepts a misspelled word (slow over thousands of texts)."""
    q, t = words(query), text if isinstance(text, Text) else Text(text)
    if not q or not t.words:
        return 0.0
    whole = "".join(q)
    if len(whole) >= 4 and whole in t.words:  # "you tube" = "youtube"
        return 1.0
    if fuzzy and len(whole) >= 7 and SequenceMatcher(None, whole, t.joined).ratio() >= 0.85:
        return 0.85
    return sum(_word(w, t, fuzzy) for w in q) / len(q)
