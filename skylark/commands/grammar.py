import re
from collections.abc import Callable
from functools import cache
from itertools import count
from typing import Any

from skylark import languages
from skylark.commands.numbers import NUMBER_PATTERN, duration_pattern, number, percent_sign_pattern, seconds
from skylark.commands.sentence import Sentence
from skylark.matching import fold

type Slots = dict[str, Any]

_TOKEN = re.compile(r"\{(?P<slot>\w+)\}|(?P<word>[\w*]+)|(?P<sign>[\[\]()|])|\s+")
_NEVER = "(?!)"
_SIGNS = {"[": "(?:", "]": ")?", "(": "(?:", ")": ")", "|": "|"}
_NUMERIC: dict[str, Callable[[str], int | None]] = {
    "number": number,
    "percentage": number,
    "duration": seconds,
}


class Grammar:
    def __init__(self, vocabularies: list[dict[str, Any]]) -> None:
        self._words: dict[str, Any] = {}
        patterns: dict[str, list[str]] = {}
        for vocabulary in vocabularies:
            _merge(self._words, vocabulary["words"])
            _merge(patterns, vocabulary["patterns"])
        self._free_slots = {
            "name": _group("name", ".+?"),
            "text": _group("text", ".+"),
            "number": _group("number", NUMBER_PATTERN),
            "percentage": f"{_group('percentage', NUMBER_PATTERN)}(?:{percent_sign_pattern()})?",
            "duration": _group("duration", duration_pattern()),
        }
        self._rules = {rule: _compile(self._alternatives(sentences)) for rule, sentences in patterns.items()}

    def read(self, rule: str, sentence: Sentence) -> Slots | None:
        found = self._rules[rule].fullmatch(f"{sentence} ")
        if not found:
            return None
        slots: Slots = {}
        for group, text in found.groupdict().items():
            if text is None:
                continue
            slot, choice, _ = group.split("__")
            if slot in _NUMERIC:
                slots[slot] = _NUMERIC[slot](text)
            else:
                slots[slot] = choice or sentence.as_said(*found.span(group))
        return None if None in slots.values() else slots

    def _alternatives(self, patterns: list[str]) -> str:
        expressions = dict.fromkeys(_TOKEN.sub(self._expression, fold(pattern)) for pattern in patterns)
        return "|".join(expressions) or _NEVER

    def _expression(self, token: re.Match[str]) -> str:
        if token["slot"]:
            return self._slot(token["slot"])
        if token["word"]:
            return token["word"].replace("*", r"\w*") + " "
        return _SIGNS.get(token[0], "")

    def _slot(self, name: str) -> str:
        if name in self._free_slots:
            return f"{self._free_slots[name]} "
        words = self._words[name]
        return f"(?:{self._choices(name, words) if isinstance(words, dict) else self._alternatives(words)})"

    def _choices(self, slot: str, words: dict[str, list[str]]) -> str:
        choices = [_group(slot, self._alternatives(spellings), choice) for choice, spellings in words.items()]
        return "|".join(choices) or _NEVER


@cache
def grammar() -> Grammar:
    return Grammar(list(languages.every("commands").values()))


def _merge(target: dict[str, Any], source: dict[str, Any]) -> None:
    for name, value in source.items():
        if isinstance(value, dict):
            _merge(target.setdefault(name, {}), value)
        else:
            target.setdefault(name, []).extend(value)


def _group(slot: str, expression: str, choice: str = "") -> str:
    return f"(?P<{slot}__{choice}>{expression})"


def _compile(expression: str) -> re.Pattern[str]:
    numbers = count()
    return re.compile(re.sub(r"(?<=\(\?P<)\w+", lambda name: f"{name[0]}__{next(numbers)}", expression))
