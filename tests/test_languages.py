import ast
import json
import os
import re
import unittest
from collections.abc import Iterator
from functools import cached_property
from pathlib import Path
from unittest import mock

from skylark import config, i18n, languages, paths
from skylark.assistant.steps import STEPS
from skylark.input.shortcuts import ACTIONS
from skylark.voice import voices
from tests.temporary import InTemporaryFolder

POLISH_LETTER = "[ąćęłńóśźżĄĆĘŁŃÓŚŹŻ]"
POLISH_WORD = re.compile(rf"{POLISH_LETTER}\w|\w{POLISH_LETTER}")
HOLE = re.compile(r"\{[^}]*\}|%\d|<[^>]+>")
WORD = re.compile(r"[A-Za-z]{2}")
QML_STRING = re.compile(r'(qsTr\(\s*)?("(?:[^"\\\n]|\\.)*")')
QML_TEXT = re.compile(
    r"\b(?:Accessible\.\w+|ToolTip\.text|text|label|title|subtitle|note|description|placeholder(?:Text)?)"
    r"\s*:([^\n;,}]*(?:\n\s*[?:+][^\n;,}]*)*)"
)
QML_NOT_SHOWN = re.compile(r'(?:(?:qsTr|\.arg)\(\s*|[=!]==?\s*)"(?:[^"\\\n]|\\.)*"')
PHRASE = re.compile(r"[A-Za-z][a-z]{2}")
SHOWING_CALLS = {
    "Check",
    "QAction",
    "addAction",
    "addMenu",
    "heading",
    "judge",
    "say",
    "setText",
    "setToolTip",
    "show_error",
    "show_message",
    "urgent",
    "warn",
}
SHOWING_RECEIVERS = {"hud", "_hud", "notice", "notifications", "failed"}
SHOWING_KEYWORDS = {"problem"}
NOT_SHOWN = {"core", "assistant", "extra", "gpu", "warn", "fail"}
SAME_IN_EVERY_LANGUAGE = {"T3 Code", "Ctrl", "Shift", "Alt"}
COMMANDS = ("skylark ", "solaar ")
TRANSLATING_CALLS = {"tr", "i18n.tr", "tr_in", "i18n.tr_in"}


class SourceFile:
    def __init__(self, path: Path) -> None:
        self.name = str(path.relative_to(paths.PACKAGE))
        self.text = path.read_text(encoding="utf-8")
        self.is_qml = path.suffix == ".qml"

    @cached_property
    def translated(self) -> set[str]:
        if self.is_qml:
            return {json.loads(string) for call, string in QML_STRING.findall(self.text) if call}
        calls = (node for node in ast.walk(ast.parse(self.text)) if isinstance(node, ast.Call))
        translating = (call for call in calls if ast.unparse(call.func) in TRANSLATING_CALLS)
        return {text for call in translating for argument in call.args for text in _strings(argument)}

    @cached_property
    def every_string(self) -> set[str]:
        if self.is_qml:
            return {json.loads(string) for _, string in QML_STRING.findall(self.text)}
        return set(_strings(ast.parse(self.text)))

    @cached_property
    def untranslated(self) -> list[str]:
        if not self.is_qml:
            return [*_shown_as_it_is(ast.parse(self.text))]
        shown = "\n".join(QML_TEXT.findall(QML_NOT_SHOWN.sub("", self.text)))
        return [text for _, string in QML_STRING.findall(shown) if _is_shown(text := json.loads(string))]


def _strings(tree: ast.AST) -> Iterator[str]:
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            yield node.value


def _shown_as_it_is(tree: ast.AST) -> Iterator[str]:
    for call in ast.walk(tree):
        if not isinstance(call, ast.Call):
            continue
        name, receiver = _called(call)
        shows = name in SHOWING_CALLS or receiver in SHOWING_RECEIVERS
        keywords = (each.value for each in call.keywords if each.arg in SHOWING_KEYWORDS)
        for argument in [*(call.args if shows else []), *keywords]:
            yield from _words_outside_calls(argument)


def _called(call: ast.Call) -> tuple[str, str]:
    path = ast.unparse(call.func).split(".")
    return path[-1], path[-2] if len(path) > 1 else ""


def _words_outside_calls(node: ast.AST) -> Iterator[str]:
    if isinstance(node, ast.Call | ast.Subscript | ast.Compare):
        return
    if isinstance(node, ast.Constant) and isinstance(node.value, str) and _is_shown(node.value):
        yield node.value
    for child in ast.iter_child_nodes(node):
        yield from _words_outside_calls(child)


def _is_shown(text: str) -> bool:
    return (
        bool(PHRASE.search(text))
        and text not in NOT_SHOWN | SAME_IN_EVERY_LANGUAGE
        and not text.startswith(COMMANDS)
    )


def needs_translation(text: str) -> bool:
    return bool(WORD.search(HOLE.sub("", text)))


def translations() -> dict[str, dict[str, str]]:
    return {code: languages.messages(code) for code in languages.available() if code != languages.SOURCE}


class Messages(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        files = [*paths.PACKAGE.rglob("*.py"), *paths.PACKAGE.rglob("*.qml")]
        cls.sources = [SourceFile(path) for path in files if not path.is_relative_to(languages.ROOT)]

    def test_every_text_has_a_translation(self) -> None:
        for language, messages in translations().items():
            for source in self.sources:
                with self.subTest(language=language, file=source.name):
                    missing = {text for text in source.translated if needs_translation(text)} - set(messages)
                    self.assertEqual(missing, set())

    def test_every_text_in_a_translated_table_has_a_translation(self) -> None:
        for messages in translations().values():
            self.assertEqual({*ACTIONS.values(), *STEPS.values()} - set(messages), set())

    def test_no_translation_is_left_over(self) -> None:
        used = {text for source in self.sources for text in source.every_string}
        for language, messages in translations().items():
            with self.subTest(language):
                self.assertEqual(set(messages) - used, set())

    def test_translations_have_the_same_holes(self) -> None:
        for messages in translations().values():
            for source, translation in messages.items():
                with self.subTest(source):
                    self.assertEqual(sorted(HOLE.findall(source)), sorted(HOLE.findall(translation)))

    def test_every_text_shown_is_translated(self) -> None:
        for source in self.sources:
            with self.subTest(source.name):
                self.assertEqual(source.untranslated, [])

    def test_no_polish_in_the_code(self) -> None:
        for source in self.sources:
            with self.subTest(source.name):
                lines = source.text.splitlines()
                self.assertEqual([line for line in lines if POLISH_WORD.search(line)], [])


class SystemLanguage(InTemporaryFolder):
    def test_follows_the_locale(self) -> None:
        cases = (
            ({"LANG": "pl_PL.UTF-8"}, "pl"),
            ({"LANG": "en_US.UTF-8"}, "en"),
            ({"LANG": "de_DE.UTF-8"}, "en"),
            ({}, "en"),
            ({"LANG": "en_US.UTF-8", "LC_MESSAGES": "pl_PL.UTF-8"}, "pl"),
            ({"LANG": "pl_PL.UTF-8", "LC_ALL": "C.UTF-8"}, "en"),
            ({"LANG": "en_US.UTF-8", "LANGUAGE": "pl:en"}, "pl"),
            ({"LANG": "C", "LANGUAGE": "pl"}, "en"),
        )
        for environment, expected in cases:
            with self.subTest(environment):
                self.assertEqual(self.language_in(environment), expected)

    def test_follows_plasma_when_the_environment_says_nothing(self) -> None:
        (self.folder / "plasma-localerc").write_text("[Formats]\nLANG=pl_PL.UTF-8\n")
        self.assertEqual(self.language_in({}), "pl")
        self.assertEqual(self.language_in({"LANG": "en_US.UTF-8"}), "en")

    def language_in(self, environment: dict[str, str]) -> str:
        def without_the_real_locale(path: Path, name: str) -> str:
            return read(path, name) if path.is_relative_to(self.folder) else ""

        read = i18n._shell_variable
        with (
            mock.patch.dict(os.environ, {**environment, "XDG_CONFIG_HOME": str(self.folder)}, clear=True),
            mock.patch.object(i18n, "_shell_variable", without_the_real_locale),
        ):
            return i18n.system_language()


class DefaultsByLanguage(unittest.TestCase):
    def test_empty_settings_follow_the_language(self) -> None:
        cases = (
            ("en", "", "en_US-lessac-medium", "open"),
            ("pl", "", "pl_PL-justyna_wg_glos-medium", "otwórz"),
            ("en", "pl", "pl_PL-justyna_wg_glos-medium", "otwórz"),
            ("pl", "auto", "pl_PL-justyna_wg_glos-medium", "Firefox"),
            ("en", "de", "de_DE-thorsten-medium", "Firefox"),
            ("en", "it", "en_US-lessac-medium", "Firefox"),
        )
        for program, spoken, voice, first_word in cases:
            with self.subTest(program=program, spoken=spoken):
                settings = config.Config(
                    ui_language=program, language=spoken, assistant_vocabulary=["Atlas"], places={"Home": "x"}
                )
                self.assertEqual(settings.voice, voice)
                self.assertEqual(settings.command_words[0], first_word)
                self.assertEqual(settings.command_words[-2:], ["Atlas", "Home"])
                self.assertEqual(
                    settings.style, languages.load(settings.spoken, "dictation").get("style", "")
                )

    def test_own_settings_stay(self) -> None:
        settings = config.Config(
            ui_language="en", language="pl", prompt="Mój styl.", tts_voice="en_GB-alba-medium"
        )
        self.assertEqual(settings.style, "Mój styl.")
        self.assertEqual((settings.voice, settings.voice_language), ("en_GB-alba-medium", "en"))

    def test_a_default_style_of_another_language_is_not_an_own_one(self) -> None:
        english = languages.load("en", "dictation")["style"]
        settings = config.Config(language="pl", prompt=english)
        self.assertEqual(settings.style, languages.load("pl", "dictation")["style"])

    def test_every_language_has_a_voice_and_words(self) -> None:
        for code in languages.available():
            with self.subTest(code):
                self.assertTrue(voices.default_for(code).startswith(code))
                self.assertLessEqual(
                    {"style", "command_style", "command_words"}, set(languages.load(code, "dictation"))
                )


class Texts(InTemporaryFolder):
    def test_said_again_in_another_language(self) -> None:
        text = i18n.tr("Downloading the voice {name}.", name="Alba")
        self.assertEqual(text, "Downloading the voice Alba.")
        self.assertIn("Alba", i18n.into(text, "pl"))
        self.assertNotEqual(i18n.into(text, "pl"), text)
        self.assertEqual(i18n.into("as it is", "pl"), "as it is")

    def test_numbers(self) -> None:
        self.assertEqual((i18n.number(1.5), i18n.number(1.5, language="pl")), ("1.5", "1,5"))

    def test_a_value_may_have_any_name(self) -> None:
        self.assertEqual(i18n.tr("{text} {language}", text="a", language="b"), "a b")
        self.assertEqual(i18n.tr_in("en", "{text} {language}", text="a", language="b"), "a b")


if __name__ == "__main__":
    unittest.main()
