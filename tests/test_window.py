import os
import unittest

from PyQt6.QtCore import Qt
from PyQt6.QtQml import QQmlExpression

from skylark import config, i18n, languages, paths
from skylark.settings.choices import SPOKEN_LANGUAGES
from skylark.setup import doctor
from tests.open_settings_window import ENGLISH_VOICE, OpenSettingsWindow

PAGES = ("start", "dictation", "model", "assistant", "voice", "screen", "memory", "health")
POLISH_VOICE = "pl_PL-justyna_wg_glos-medium"
DPI_SWITCH = "MX Vertical\nDPI Switch"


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


class MouseButton(OpenSettingsWindow):
    def test_solaar_shows_only_when_it_is_installed(self) -> None:
        self.show_page("dictation")
        self.assertIn("Any mouse", self.texts())
        self.assertNotIn("Logitech through Solaar", self.texts())
        self.solaar_installed = True
        self.backend.mouseButton.changed.emit()
        self.wait(100)
        self.assertIn("Logitech through Solaar", self.texts())
        self.assertNotIn("The mouse button alone, or together with this key.", self.texts())

    def test_connecting_and_giving_back(self) -> None:
        self.solaar_installed = True
        mouse_button = self.backend.mouseButton
        self.show_page("dictation")
        mouse_button.find()
        self.wait_for_jobs()
        self.assertEqual(mouse_button.found, [{"id": DPI_SWITCH, "label": "DPI Switch · MX Vertical"}])
        mouse_button.use(DPI_SWITCH)
        self.wait_for_jobs()
        self.assertLessEqual(
            {
                "You hold “DPI Switch” and speak.",
                "Disconnect",
                "The mouse button alone, or together with this key.",
            },
            self.texts(),
        )
        mouse_button.giveBack()
        self.wait_for_jobs()
        self.assertEqual((self.solaar_button, self.warnings), ("", []))


class Voices(OpenSettingsWindow):
    def test_the_voice_follows_the_spoken_language(self) -> None:
        voices, settings = self.backend.voices, self.backend.settings
        self.assertEqual(voices.chosen["name"], ENGLISH_VOICE)
        settings.set("language", "pl")
        self.wait(3000, lambda: voices.chosen["installed"])
        self.wait_for_jobs()
        self.assertEqual(self.fetched, [POLISH_VOICE])
        self.assertEqual((voices.chosen["id"], voices.chosen["name"]), ("", POLISH_VOICE))
        self.assertEqual(settings.config.tts_voice, "")

    def test_a_chosen_voice_is_kept_until_another_language_is_spoken(self) -> None:
        self.fetch_voice(POLISH_VOICE)
        voices, settings = self.backend.voices, self.backend.settings
        settings.set("language", "pl")
        voices.pick(POLISH_VOICE)
        settings.set("ui_language", "pl")
        self.assertEqual(settings.config.tts_voice, POLISH_VOICE)
        settings.set("language", "en")
        self.assertEqual((settings.config.tts_voice, voices.chosen["name"]), ("", ENGLISH_VOICE))
        self.assertEqual(config.load()[0].tts_voice, "")


class Shortcuts(OpenSettingsWindow):
    def test_a_shortcut_is_recorded_only_after_it_is_asked_for(self) -> None:
        self.show_page("dictation")
        self.window.requestActivate()
        fields = self.items_of("ShortcutField")
        box = next(child for child in fields[0].childItems() if child.property("recording") is not None)
        box.forceActiveFocus()
        self.press(Qt.Key.Key_K, Qt.KeyboardModifier.MetaModifier)
        self.assertEqual(self.backend.settings.config.shortcut_dictate, "Meta+Alt+Space")
        self.press(Qt.Key.Key_Return)
        self.assertTrue(box.property("recording"))
        self.press(Qt.Key.Key_K, Qt.KeyboardModifier.MetaModifier)
        self.assertFalse(box.property("recording"))
        self.assertEqual(config.load()[0].shortcut_dictate, "Meta+K")
        self.wait(1000, lambda: len(self.recorded_keys()) == 2)
        self.assertEqual(self.recorded_keys(), [True, False])

    def recorded_keys(self) -> list[bool]:
        return [message["on"] for message in self.sent if message["cmd"] == "record_keys"]


class Knowledge(OpenSettingsWindow):
    def test_facts(self) -> None:
        knowledge = self.backend.knowledge
        knowledge.addFact("the server is Atlas")
        knowledge.addFact("the car\nis red")
        knowledge.changeFact(0, "the server is Atlas")
        self.assertEqual(knowledge.facts, ["the server is Atlas", "the car is red"])
        knowledge.forgetFact(1)
        self.assertEqual(knowledge.facts, ["the server is Atlas"])

    def test_places_keep_their_order(self) -> None:
        knowledge = self.backend.knowledge
        knowledge.addPlace("Home", "home.example")
        knowledge.addPlace("Mail", "http://mail.example")
        knowledge.changePlace("Home", "House", "home.example")
        places = {"House": "https://home.example", "Mail": "http://mail.example"}
        self.assertEqual(list(config.load()[0].places.items()), list(places.items()))
        knowledge.removePlace("House")
        self.assertEqual(config.load()[0].places, {"Mail": "http://mail.example"})

    def test_renaming_a_place_leaves_the_focus_in_the_next_field(self) -> None:
        self.backend.knowledge.addPlace("Home", "home.example")
        self.show_page("memory")
        self.window.requestActivate()
        name, address = self.items_of("Field")[:2]
        name.forceActiveFocus()
        self.press(Qt.Key.Key_X)
        self.press(Qt.Key.Key_Tab)
        self.wait(100)
        self.assertEqual(self.backend.knowledge.places[0]["name"], "Homex")
        self.assertTrue(address.hasActiveFocus())


class SavedSettings(OpenSettingsWindow):
    def test_a_change_from_outside(self) -> None:
        config.write("ui_language", "pl")
        os.utime(paths.CONFIG_FILE, (1, 1))
        self.backend.settings.reload_if_edited()
        title = i18n.tr_in("pl", "{name}: settings", name=self.backend.app.name)
        self.assertEqual(self.window.property("title"), title)

    def test_a_control_returns_to_the_old_value_when_saving_fails(self) -> None:
        self.show_page("dictation")
        said = []
        self.backend.jobs.said.connect(lambda text, _is_problem: said.append(text))
        paths.CONFIG_FILE.write_text("broken = ")
        toggle = self.items_of("Toggle")[0]
        toggle.forceActiveFocus()
        before = toggle.property("checked")
        self.press(Qt.Key.Key_Space)
        self.assertEqual(toggle.property("checked"), before)
        self.assertEqual(len(said), 1)


if __name__ == "__main__":
    unittest.main()
