import unittest

from PyQt6.QtQml import QQmlExpression

from skylark import languages
from skylark.settings.choices import SPOKEN_LANGUAGES
from skylark.setup import doctor
from tests.open_settings_window import OpenSettingsWindow

PAGES = ("start", "dictation", "model", "assistant", "voice", "screen", "memory", "health")


class Pages(OpenSettingsWindow):
    def untranslated(self, language: str) -> set[str]:
        messages = languages.messages(language)
        same_in_both = set(messages.values())
        return {
            text for text in self.texts() if messages.get(text, text) != text and text not in same_in_both
        }

    def test_every_page_in_every_language(self) -> None:
        for language in languages.available():
            self.backend.settings.set("ui_language", language)
            for page in PAGES:
                self.show_page(page)
                with self.subTest(language=language, page=page):
                    self.assertEqual(self.warnings, [])
                    self.assertGreater(len(self.texts()), 8)
                    self.assertEqual(self.untranslated(language), set())

    def test_an_open_page_is_translated_at_once(self) -> None:
        for page in PAGES:
            self.backend.settings.set("ui_language", "en")
            self.show_page(page)
            self.backend.settings.set("ui_language", "pl")
            with self.subTest(page):
                shown_by_the_doctor = {"System packages"} if page == "health" else set()
                self.assertEqual(self.untranslated("pl") - shown_by_the_doctor, set())

    def test_texts_reach_qml_as_plain_strings(self) -> None:
        for text in ("app.title", "choices.programLanguages[0].label", "choices.microphones[0].label"):
            with self.subTest(text):
                kind = QQmlExpression(self.engine.rootContext(), self.window, f"typeof {text}")
                self.assertEqual(kind.evaluate()[0], "string")

    def test_every_spoken_language_has_a_translated_name(self) -> None:
        self.assertEqual(
            [name for name in SPOKEN_LANGUAGES.values() if name not in languages.messages("pl")], []
        )

    def test_the_sidebar_shows_the_worst_problem(self) -> None:
        diagnostics = self.backend.diagnostics
        for states, worst in ((["ok"], ""), (["ok", "warn"], "warn"), (["warn", "fail", "ok"], "fail")):
            self.replace(
                doctor, "run", lambda *_, states=states: [doctor.Check("core", "", state) for state in states]
            )
            diagnostics.check()
            self.wait(3000, lambda: not diagnostics.checking)
            self.assertEqual(diagnostics.worstProblem, worst)


if __name__ == "__main__":
    unittest.main()
