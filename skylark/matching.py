import re
import unicodedata
from difflib import SequenceMatcher
from functools import lru_cache
from itertools import repeat, takewhile

_EXACT, _NEARLY, _INFLECTED, _SIMILAR = 1.0, 0.85, 0.65, 0.6
_COMMON_START, _LONGEST_SAID_ENDING, _LONGEST_OWN_ENDING = 4, 3, 2


def fold(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", (text or "").lower().replace("ł", "l"))
    return "".join(char for char in decomposed if not unicodedata.combining(char))


def words(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", fold(text))


class Text:
    __slots__ = ("joined", "spaced")

    def __init__(self, text: str) -> None:
        own = words(text)
        self.joined = "".join(own)
        self.spaced = f" {' '.join(own)} "

    @property
    def words(self) -> list[str]:
        return self.spaced.split()


def score(query: str | Text, text: str | Text, fuzzy: bool = True) -> float:
    query = query if isinstance(query, Text) else Text(query)
    text = text if isinstance(text, Text) else Text(text)
    said, joined = query.words, query.joined
    if not said or not text.joined:
        return 0.0
    if len(joined) >= 4 and f" {joined} " in text.spaced:
        return _EXACT
    if fuzzy and len(joined) >= 7 and _alike(joined, text.joined, 0.85):
        return _NEARLY
    return sum(_word_score(word, text, fuzzy) for word in said) / len(said)


def resemblance(query: str, text: str) -> tuple[float, float]:
    return score(query, text), SequenceMatcher(None, fold(query), fold(text)).ratio()


def same_name(said: str, name: str) -> bool:
    said_words = [_phonetic(word) for word in fold(re.sub(r"[^\w ]", " ", said)).split()]
    name_words = [_phonetic(word) for word in words(name)]
    if not said_words or not name_words:
        return False
    if "".join(said_words) == "".join(name_words):
        return True
    return all(any(_same_but_for_ending(word, own) for own in name_words) for word in said_words)


def _word_score(word: str, text: Text, fuzzy: bool) -> float:
    if f" {word} " in text.spaced:
        return _EXACT
    if len(word) < 2:
        return 0.0
    if f" {word}" in text.spaced:
        return _NEARLY
    if len(word) >= 5 and f" {word[:-2]}" in text.spaced:
        return _INFLECTED
    if len(word) >= 3 and word in text.spaced:
        return _SIMILAR
    if len(word) >= 7 and word in text.joined:
        return _NEARLY
    if fuzzy and len(word) >= 5 and any(map(_misspelled, repeat(word), text.words)):
        return _SIMILAR
    return 0.0


@lru_cache(maxsize=4096)
def _misspelled(word: str, own: str) -> bool:
    return abs(len(own) - len(word)) <= 2 and _alike(word, own, 0.8)


def _alike(said: str, own: str, least: float) -> bool:
    shared = min(len(said) - len(set(said) - set(own)), len(own) - len(set(own) - set(said)))
    if 2 * shared / (len(said) + len(own)) < least:
        return False
    matcher = SequenceMatcher(None, said, own)
    return matcher.quick_ratio() >= least and matcher.ratio() >= least


def _phonetic(word: str) -> str:
    return word.replace("ks", "x")


def _same_but_for_ending(said: str, own: str) -> bool:
    if said == own:
        return True
    common = _common_start(said, own)
    return (
        common >= _COMMON_START
        and len(said) - common <= _LONGEST_SAID_ENDING
        and len(own) - common <= _LONGEST_OWN_ENDING
    )


def _common_start(first: str, second: str) -> int:
    return sum(1 for _ in takewhile(lambda pair: pair[0] == pair[1], zip(first, second, strict=False)))
