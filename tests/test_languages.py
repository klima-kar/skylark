"""python3 -m unittest discover -s tests"""

import ast
import json
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).parent.parent))
from skylark import languages
from skylark import brand  # noqa: E402
from skylark import config  # noqa: E402
from skylark.setup import downloads as fetch  # noqa: E402
from skylark import i18n  # noqa: E402
from skylark.input import layout  # noqa: E402
from skylark.commands import parser as quick  # noqa: E402
from skylark.input import shortcuts  # noqa: E402
from skylark.assistant import turns  # noqa: E402
from skylark.input import typer  # noqa: E402

CODE = Path(config.__file__).parent
POLISH = re.compile(r"[ąćęłńóśźżĄĆĘŁŃÓŚŹŻ]")
HOLE = re.compile(r"\{[^}]*\}|%\d|<[^>]+>")


def strings(path: Path) -> list[tuple[str, bool]]:
    """Every string in a file, and whether it is handed to tr() or qsTr()."""
    text = path.read_text(encoding="utf-8")
    if path.suffix == ".qml":
        code = re.sub(r"(?m)(^|\s)//.*$", "", text)
        return [(json.loads(m[2]), bool(m[1])) for m in re.finditer(r'(qsTr\()?("(?:[^"\\\n]|\\.)*")', code)]
    tree = ast.parse(text)
    docs = {id(n.value) for n in ast.walk(tree) if isinstance(n, ast.Expr)}
    told = {id(leaf) for n in ast.walk(tree) if isinstance(n, ast.Call) and ast.unparse(n.func) in ("tr", "i18n.tr", "tr_in", "i18n.tr_in")
            for arg in n.args for leaf in ast.walk(arg)}
    return [(n.value, id(n) in told) for n in ast.walk(tree)
            if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in docs]


class Catalogues(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.files = {p: strings(p) for p in (*CODE.rglob("*.py"), *CODE.rglob("*.qml"))}

    def test_complete_and_without_leftovers(self):
        used = {s for found in self.files.values() for s, _ in found}
        for code in set(languages.available()) - {"en"}:
            words = languages.messages(code)
            with self.subTest(code):
                for path, found in self.files.items():
                    missing = [s for s, told in found if told and re.search(r"[A-Za-z]{2}", HOLE.sub("", s)) and s not in words]
                    self.assertEqual(missing, [], path.name)
                self.assertEqual([k for k in words if k not in used and k != "language"], [])

    def test_tables_given_to_tr(self):
        tables = [brand.TAGLINE, *shortcuts.ACTIONS.values(), *turns._STEPS.values()]
        for code in set(languages.available()) - {"en"}:
            self.assertEqual([s for s in tables if s not in languages.messages(code)], [])

    def test_a_value_may_have_any_name(self):
        self.assertEqual(str(i18n.tr("{text} {language}", text="a", language="b")), "a b")
        self.assertEqual(str(i18n.tr_in("en", "{text} {language}", text="a", language="b")), "a b")

    def test_the_holes_are_the_same(self):
        for code in set(languages.available()) - {"en"}:
            for source, text in languages.messages(code).items():
                with self.subTest(source):
                    self.assertEqual(sorted(HOLE.findall(source)), sorted(HOLE.findall(text)))

    def test_no_text_is_only_polish(self):
        # These hold words to recognise or defaults per language, not texts to show.
        data = {"quick.py", "gate.py", "config.py", "doctor.py", "desk.py", "local.py", "match.py", "typer.py", "worker.py"}
        for path, found in self.files.items():
            if path.name not in data:
                self.assertEqual([s for s, _ in found if POLISH.search(s)], [], path.name)


class System(unittest.TestCase):
    def ask(self, plasma="", **env):
        with tempfile.TemporaryDirectory() as tmp:
            if plasma:
                (Path(tmp) / "plasma-localerc").write_text(f"[Formats]\nLANG={plasma}\n")
            with mock.patch.dict(os.environ, {**env, "XDG_CONFIG_HOME": tmp}, clear=True), \
                    mock.patch.object(i18n, "_setting", lambda p, k, real=i18n._setting: real(p, k) if tmp in str(p) else ""):
                return i18n.system_language()

    def test_polish_only_on_a_polish_system(self):
        for env, want in (({"LANG": "pl_PL.UTF-8"}, "pl"), ({"LANG": "en_US.UTF-8"}, "en"), ({"LANG": "de_DE.UTF-8"}, "en"), ({}, "en"),
                          ({"LANG": "en_US.UTF-8", "LC_MESSAGES": "pl_PL.UTF-8"}, "pl"), ({"LANG": "pl_PL.UTF-8", "LC_ALL": "C.UTF-8"}, "en"),
                          ({"LANG": "en_US.UTF-8", "LANGUAGE": "pl:en"}, "pl"), ({"LANG": "C", "LANGUAGE": "pl"}, "en"), ({"plasma": "pl_PL.UTF-8"}, "pl")):
            with self.subTest(env):
                self.assertEqual(self.ask(**env), want)


class ByLanguage(unittest.TestCase):
    def test_what_is_left_empty_follows(self):
        for ui, spoken, voice, word in (("en", "", "en_US-lessac-medium", "open"), ("pl", "", "pl_PL-justyna_wg_glos-medium", "otwórz"),
                                        ("en", "pl", "pl_PL-justyna_wg_glos-medium", "otwórz"), ("pl", "auto", "pl_PL-justyna_wg_glos-medium", None),
                                        ("en", "de", "de_DE-thorsten-medium", None), ("en", "it", "en_US-lessac-medium", None)):
            with self.subTest(f"{ui} {spoken}"):
                c = config.Config(ui_language=ui, language=spoken, assistant_vocabulary=["Atlas"], places={"Home": "x"})
                self.assertEqual(c.voice, voice)
                self.assertEqual(c.command_words[0] == word, word is not None)
                self.assertEqual(c.command_words[-2:], ["Atlas", "Home"])
                self.assertEqual(c.style, config.STYLE.get(c.spoken, ""))

    def test_what_is_set_stays(self):
        c = config.Config(ui_language="en", language="pl", prompt="Mój styl.", tts_voice="en_GB-alba-medium")
        self.assertEqual((c.style, c.voice, c.voice_language), ("Mój styl.", "en_GB-alba-medium", "en"))

    def test_every_language_with_texts_has_a_voice_and_hints(self):
        for code in languages.available():
            self.assertTrue(config.default_voice(code).startswith(code))
            self.assertIn(code, config.STYLE)
            self.assertIn(code, config.COMMAND_WORDS)
        self.assertEqual({v[0] for v in fetch.VOICES.values()} - {n[:2] for n in fetch.VOICES}, set())


class Texts(unittest.TestCase):
    def setUp(self):
        self.addCleanup(i18n.use, i18n.current())

    def test_said_again_in_another_language(self):
        i18n.use("en")
        text = i18n.tr("Downloading the voice {name}.", name="Alba")
        self.assertEqual(text, "Downloading the voice Alba.")
        self.assertIn("Alba", i18n.into(text, "pl"))
        self.assertNotEqual(i18n.into(text, "pl"), text)
        self.assertEqual(i18n.into("as it is", "pl"), "as it is")
        self.assertEqual((i18n.number(1.5), i18n.number(1.5, language="pl")), ("1.5", "1,5"))


ENGLISH = {
    "Scroll down": {"do": "scroll", "amount": 8}, "Scroll down a little bit.": {"do": "scroll", "amount": 4}, "A little higher": {"do": "scroll", "amount": -4},
    "Scroll to the bottom of the page": {"do": "scroll", "amount": 150}, "Stop talking.": {"do": "stop"}, "Never mind": {"do": "stop"},
    "Make it full screen": {"do": "window", "query": "active", "action": "fullscreen"},
    "Move Firefox to the right screen and maximize it": {"do": "window", "query": "Firefox", "action": "maximize", "monitor": "right"},
    "Close this tab": {"do": "tab", "combo": "ctrl+w"}, "Can you open Steam, please?": {"do": "open", "query": "Steam", "monitor": None, "page": False},
    "Go to YouTube": {"do": "open", "query": "YouTube", "monitor": None, "page": True}, "Set the volume to 45%": {"do": "volume", "level": 45},
    "Click the save button": {"do": "click", "name": "save", "kind": "button"}, "Click number 25": {"do": "number", "n": 25},
    "What time is it?": {"do": "time"}, "Set a timer for half an hour": {"do": "remind", "seconds": 1800, "text": ""},
    "Remind me in 10 minutes to take the pizza out": {"do": "remind", "seconds": 600, "text": "take the pizza out"},
    "Remember that the server is called Atlas": {"do": "remember", "text": "the server is called Atlas"},
    # For the assistant.
    "Open my mail and check for new messages": None, "How much space is left on the disk?": None, "Show me how to install it": None,
    "Close all windows that do nothing": None, "Go to the project shop and add an export": None,
}


class English(unittest.TestCase):
    def test_simple_commands(self):
        for said, want in ENGLISH.items():
            with self.subTest(said):
                self.assertEqual(quick.parse(said), want)


class Layouts(unittest.TestCase):
    def setUp(self):
        if not layout.keys("us"):
            self.skipTest("no libxkbcommon")

    def test_the_layout_decides_what_can_be_typed(self):
        text = "Zażółć „gęślą” jaźń… straße"
        self.assertEqual(typer.to_typeable(text, layout.keys("pl")), 'Zażółć "gęślą" jaźń... strasse' if "ß" not in layout.keys("pl") else 'Zażółć "gęślą" jaźń... straße')
        self.assertEqual(typer.to_typeable(text, layout.keys("us")), 'Zazolc "gesla" jazn... strasse')
        self.assertNotEqual(layout.keys("de")["z"], layout.keys("us")["z"])


if __name__ == "__main__":
    unittest.main()
