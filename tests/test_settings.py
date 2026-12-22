import tomllib
import unittest
from typing import Any

from skylark import config, i18n, paths
from tests.temporary import InTemporaryFolder

FILE = """
language = "pl"
vocabulary = [
  "a [b]",
  "c",
]
tts_speed = 2.0

[places]
"Home" = "https://home.example/"
"""


class SettingsFile(InTemporaryFolder):
    def setUp(self) -> None:
        super().setUp()
        self.replace(paths, "CONFIG_FILE", self.folder / "skylark/config.toml")

    def store(self, text: str) -> None:
        paths.CONFIG_FILE.parent.mkdir(exist_ok=True)
        paths.CONFIG_FILE.write_text(text)

    def stored(self) -> dict[str, Any]:
        return tomllib.loads(paths.CONFIG_FILE.read_text())


class Load(SettingsFile):
    def test_no_file_means_the_defaults(self) -> None:
        self.assertEqual(config.load(), (config.Config(), None))

    def test_values_replace_the_defaults(self) -> None:
        self.store(FILE)
        expected = config.Config(
            language="pl", vocabulary=["a [b]", "c"], tts_speed=2, places={"Home": "https://home.example/"}
        )
        self.assertEqual(config.load(), (expected, None))

    def test_unknown_settings_are_reported_and_the_rest_works(self) -> None:
        self.store('zebra = 1\nhud = false\napple = 2\nui_language = "en"\n')
        loaded, problem = config.load()
        self.assertFalse(loaded.hud)
        self.assertTrue(problem.readable)
        self.assertEqual(str(problem), "unknown settings: apple, zebra")

    def test_a_broken_file_gives_the_defaults(self) -> None:
        self.store("hud = ")
        loaded, problem = config.load()
        self.assertEqual(loaded, config.Config())
        self.assertFalse(problem.readable)
        self.assertIn(str(paths.CONFIG_FILE), str(problem))

    def test_the_language_of_the_program_is_used(self) -> None:
        self.store('ui_language = "pl"\n')
        config.load()
        self.assertEqual(i18n.current(), "pl")


class Write(SettingsFile):
    def test_the_first_setting_makes_the_file(self) -> None:
        config.write("hud", False)
        self.assertEqual(self.stored(), {"hud": False})

    def test_changes_one_value_and_keeps_the_rest(self) -> None:
        self.store(FILE + "[unknown]\nx = 1\n")
        before = self.stored()
        config.write("tts_speed", 1.25)
        self.assertEqual(self.stored(), before | {"tts_speed": 1.25})

    def test_a_link_stays_a_link(self) -> None:
        self.store("")
        real = self.folder / "real.toml"
        paths.CONFIG_FILE.rename(real)
        paths.CONFIG_FILE.symlink_to(real)
        config.write("hud", False)
        self.assertTrue(paths.CONFIG_FILE.is_symlink())
        self.assertEqual(real.read_text(), "hud = false\n")

    def test_the_file_keeps_its_permissions(self) -> None:
        self.store("")
        paths.CONFIG_FILE.chmod(0o600)
        config.write("hud", False)
        self.assertEqual(paths.CONFIG_FILE.stat().st_mode & 0o777, 0o600)

    def test_a_broken_file_is_not_overwritten(self) -> None:
        self.store("hud = ")
        with self.assertRaises(ValueError):
            config.write("hud", False)
        self.assertEqual(paths.CONFIG_FILE.read_text(), "hud = ")

    def test_special_characters(self) -> None:
        words = ['z "q"', "ż]", "back\\slash", "two\nlines", "# no comment"]
        places = {
            word: f"https://{number}.example/" for number, word in enumerate([*words, "a.b", "", "Zürich"])
        }
        config.write("vocabulary", words)
        config.write("places", places)
        self.assertEqual(self.stored(), {"vocabulary": words, "places": places})

    def test_the_places_stay_last(self) -> None:
        self.store(FILE)
        config.write("hud", False)
        text = paths.CONFIG_FILE.read_text()
        self.assertLess(text.index("hud"), text.index("[places]"))
        self.assertEqual(self.stored()["places"], {"Home": "https://home.example/"})
        config.write("places", {})
        self.assertEqual(self.stored()["places"], {})

    def test_every_setting_survives(self) -> None:
        changed = config.Config(
            ui_language="en", places={"x": "y"}, vocabulary=["a"], idle_unload_minutes=0.5
        )
        for name in config.setting_names():
            config.write(name, getattr(changed, name))
        self.assertEqual(config.load(), (changed, None))


if __name__ == "__main__":
    unittest.main()
