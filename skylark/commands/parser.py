from functools import cache

from skylark import languages
from skylark.commands.grammar import grammar
from skylark.commands.intents import BUILDERS_BY_PRECEDENCE, Intent
from skylark.commands.sentence import Sentence
from skylark.matching import fold

_LONGEST_COMMAND = 140
_MOST_WORDS_IN_A_NAME = 5
_FREE_TEXT = {"remind", "search", "remember"}


def parse(text: str) -> Intent | None:
    whole = Sentence.of(text).without_fillers(at_the_end=False)
    short = whole.without_fillers()
    command = _command(short)
    if short == whole:
        return command
    with_closing_filler = _command(whole)
    if with_closing_filler and (with_closing_filler["do"] == "click" or not command):
        return with_closing_filler
    return command


def plain(text: str) -> str:
    return str(Sentence.of(text).without_fillers())


def routine_name(text: str) -> str:
    spoken = grammar().read("routine", Sentence.of(text).without_fillers())
    return spoken["text"] if spoken else text


def _command(sentence: Sentence) -> Intent | None:
    if not 0 < len(str(sentence)) <= _LONGEST_COMMAND:
        return None
    for rule, build in BUILDERS_BY_PRECEDENCE.items():
        slots = grammar().read(rule, sentence)
        intent = None if slots is None else build(**slots)
        if intent:
            return None if _is_more_than_a_name(intent) else intent
    return None


def _is_more_than_a_name(intent: Intent) -> bool:
    if intent["do"] in _FREE_TEXT:
        return False
    first, *others = Sentence.of(intent.get("query") or intent.get("name") or "").folded or ("",)
    return (
        len(others) >= _MOST_WORDS_IN_A_NAME
        or first in _clause_words("clause_words")
        or any(word in _clause_words("clause_words") | _clause_words("clause_joints") for word in others)
    )


@cache
def _clause_words(kind: str) -> frozenset[str]:
    vocabularies = languages.every("commands").values()
    return frozenset(fold(word) for vocabulary in vocabularies for word in vocabulary[kind])
