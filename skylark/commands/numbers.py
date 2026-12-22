import re
from functools import cache

from skylark import languages
from skylark.matching import fold

NUMBER_PATTERN = r"\d+|[a-z]+(?: [a-z]+)?"
_FIRST_TENS, _HUNDRED = 20, 100
_SECONDS = {"second": 1, "minute": 60, "hour": 3600}


def number(text: str) -> int | None:
    said = [word for word in fold(text).split() if not _quantity("percent").match(word)]
    if len(said) == 1 and said[0].isdigit():
        return int(said[0])
    values = [_values()[word] for word in said if word in _values()]
    return sum(values) if len(values) == len(said) and _is_one_number(values) else None


def seconds(text: str) -> int | None:
    *count, unit = text.split()
    amount = _count(" ".join(count))
    if amount is None:
        return None
    return int(amount * next(length for name, length in _SECONDS.items() if _quantity(name).fullmatch(unit)))


def percent_sign_pattern() -> str:
    return f" ?(?:%|{_alternatives('percent')})"


def duration_pattern() -> str:
    units = "|".join(_alternatives(name) for name in _SECONDS)
    return f"(?:[a-z0-9]+ (?:[a-z]+ )?)?(?:{units})"


def _is_one_number(values: list[int]) -> bool:
    match values:
        case [_]:
            return True
        case [tens, last]:
            return tens == _HUNDRED or last < _FIRST_TENS <= tens
        case [hundred, tens, last]:
            return hundred == _HUNDRED and last < _FIRST_TENS <= tens
        case _:
            return False


def _count(text: str) -> float | None:
    if not text or _quantity("one").fullmatch(text):
        return 1
    return 0.5 if _quantity("half").fullmatch(text) else number(text)


@cache
def _values() -> dict[str, int]:
    return {
        fold(word): int(value)
        for vocabulary in languages.every("commands").values()
        for value, spellings in vocabulary["numbers"].items()
        for word in spellings
    }


@cache
def _quantity(name: str) -> re.Pattern[str]:
    return re.compile(_alternatives(name))


def _alternatives(name: str) -> str:
    vocabularies = languages.every("commands").values()
    spellings = [word for vocabulary in vocabularies for word in vocabulary["quantities"].get(name, [])]
    return "|".join(fold(word).replace("*", r"\w*") for word in spellings)
