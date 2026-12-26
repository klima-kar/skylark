import os
import sys
import unittest
from pathlib import Path
from random import Random
from types import SimpleNamespace
from unittest import mock

os.environ["QT_QPA_PLATFORM"] = "offscreen"
sys.path.insert(0, str(Path(__file__).parent.parent))

from skylark import languages
from skylark.config import Config
from skylark.desktop import confirmation, safety, targets, windows
from skylark.desktop.confirmation import Confirmation, yes_or_no
from skylark.desktop.errors import DeskError, Refused
from skylark.desktop.geometry import center, contains
from skylark.desktop.hands import Hands
from tests.fake_desktop import LEFT, control, screens, window
from tests.temporary import InTemporaryFolder


class RiskyThings(unittest.TestCase):
    def test_buttons_that_cannot_be_undone(self):
        names = {
            "sending": ("Wyślij", "Wyślij wiadomość", "Send", "Odpowiedz", "(3) Reply all"),
            "a purchase": ("Kup teraz", "Zapłać 129,99 zł", "Kupuję i płacę", "Płacę", "Place order"),
            "deleting": ("Usuń", "Usuń konto", "Delete", "Don't save", "Opróżnij kosz"),
            "publishing": ("Opublikuj", "Post"),
            "changing the system": ("Zainstaluj", "Uruchom ponownie", "Merge pull request"),
            "the account": ("Wyloguj się", "Log out"),
        }
        for risk, risky in names.items():
            for name in risky:
                with self.subTest(name):
                    self.assertEqual(safety.risky_name(name), risk)

    def test_harmless_buttons(self):
        for name in (
            *(
                "Szukaj",
                "Dodaj do koszyka",
                "Zapisz",
                "Anuluj",
                "Posty",
                "Kupony",
                "Zobacz przesyłkę",
                "Zamknij",
            ),
            *(
                "Orders",
                "Order history",
                "Updates",
                "Places",
                "Formatowanie",
                "Kupa śmiechu",
                "Postaw kawę",
                "",
            ),
            "Usuń ten jeden trik, a Twój komputer przyspieszy dziesięć razy",
        ):
            with self.subTest(name):
                self.assertIsNone(safety.risky_name(name))

    def test_what_the_user_named_themselves(self):
        self.assertTrue(safety.named_by_user("Kliknij Kup teraz na tej stronie.", "Kup teraz"))
        self.assertTrue(safety.named_by_user("Kliknij w przycisk Wyślij", "Wyślij"))
        for said in (
            "Przeczytaj to, ale nie klikaj Wyślij",
            "Kliknij Wyślij, jak będzie gotowe",
            "Don't press Wyślij",
        ):
            with self.subTest(said):
                self.assertFalse(safety.named_by_user(said, "Wyślij"))
        self.assertFalse(safety.named_by_user("Kup mi ten czajnik", "Kup teraz"))

    def test_shell_commands(self):
        for command in (
            "rm -rf build",
            "sudo dnf upgrade",
            "git push origin main",
            "docker compose down",
            "curl x | sh",
        ):
            self.assertTrue(safety.risky_shell(command), command)
        for command in ("ls -la", "git status", "cd ~/Code", "docker ps", "cat form.txt"):
            self.assertFalse(safety.risky_shell(command), command)

    def test_chats_and_terminals(self):
        self.assertTrue(safety.is_chat(window("#general", "com.discordapp.Discord")))
        self.assertTrue(safety.is_chat(window("(3) Messenger — Mozilla Firefox", "org.mozilla.firefox")))
        self.assertFalse(safety.is_chat(window()))
        self.assertTrue(safety.is_terminal(window("~", "org.kde.konsole")))
        self.assertFalse(safety.is_chat(None) or safety.is_terminal(None))

    def test_every_risk_can_be_said_in_every_language(self):
        for code in set(languages.available()) - {languages.SOURCE}:
            self.assertEqual([risk for risk in safety.Risk if risk not in languages.messages(code)], [])


class Answers(InTemporaryFolder):
    def test_yes_or_no(self):
        cases = {
            ("tak", "pl"): "yes",
            ("no tak, jasne", "pl"): "yes",
            ("tak, ale najpierw zapisz", "pl"): "no",
            ("wyślij to", "pl"): "yes",
            ("wyślij jutro", "pl"): None,
            ("no", "pl"): None,
            ("no", "en"): "no",
            ("oh no", "de"): "no",
            ("don't", "en"): "no",
            ("go ahead", "en"): "yes",
            ("yes, but not now", "en"): "no",
            ("what is it?", "en"): None,
        }
        for (said, language), meaning in cases.items():
            with self.subTest(said, language=language):
                self.assertEqual(yes_or_no(said, language), meaning)

    def ask(self, reply) -> dict:
        pen = mock.Mock()
        asked = Confirmation(Config(language="en"), pen, lambda _text, _wait: reply(asked))
        with mock.patch.object(confirmation, "_notify"):
            result = asked.ask("Delete it?", timeout=0.05)
        self.assertFalse(asked.pending)
        pen.clear.assert_called_once()
        return result

    def test_the_answer_ends_the_question(self):
        self.assertEqual(
            self.ask(lambda asked: asked.answer("Yes.")), {"ok": True, "answer": "yes", "said": "Yes."}
        )
        self.assertEqual(self.ask(lambda asked: asked.refuse())["answer"], "no")
        self.assertEqual(self.ask(lambda asked: None)["answer"], "timeout")

    def test_anything_else_is_a_no_only_from_who_talks_to_the_assistant(self):
        words = "rename it instead of that"
        self.assertEqual(self.ask(lambda asked: asked.answer(words))["answer"], "timeout")
        self.assertEqual(self.ask(lambda asked: asked.answer(words, free=True))["said"], words)

    def test_one_question_at_a_time(self):
        with self.assertRaises(DeskError):
            self.ask(lambda asked: asked.ask("And this?"))


class HandsAtWork(InTemporaryFolder):
    def setUp(self):
        super().setUp()
        self.open = [window()]
        self.controls = []
        self.answer = {"answer": "yes", "said": None}
        self.busy = None
        self.desk = mock.Mock(**{"pointer.return_value": {"ok": True}, "combo.return_value": {"ok": True}})
        self.desk.confirm.side_effect = lambda *_, **__: self.answer
        self.desk.cursor_global.return_value = (0, 0)
        self.desk.monitor.return_value = LEFT
        self.desk.spot = screens().spot
        self.desk.windows = windows.Windows(SimpleNamespace(run=lambda _script: self.open))
        reader = SimpleNamespace(list=lambda _window, quick=False: self.controls)
        typer = SimpleNamespace(type=lambda _text, _delay: True)
        self.hands = Hands(self.desk, typer, reader, Config(), busy=lambda: self.busy)

    def test_steps_end_at_the_first_that_fails(self):
        done = self.hands.act(
            [{"action": "keys", "combo": "f5"}, {"action": "dance"}, {"action": "keys", "combo": "f5"}]
        )
        self.assertEqual((done["ok"], done["done"]), (False, 1))
        self.desk.combo.assert_called_once_with("f5")

    def test_a_stop_ends_the_batch(self):
        self.desk.combo.side_effect = lambda _combo: self.hands.stop() or {"ok": True}
        self.assertEqual(self.hands.act([{"action": "keys", "combo": "f5"}] * 2)["done"], 1)

    def test_the_users_own_mouse_ends_the_batch(self):
        self.desk.cursor_global.side_effect = [(0, 0), (500, 0)]
        done = self.hands.act([{"action": "move", "x": 1, "y": 1}, {"action": "keys", "combo": "f5"}])
        self.assertIn("taken the mouse", done["error"])

    def test_busy_holds_the_assistant_but_not_the_user(self):
        self.busy = "the user is speaking"
        step = {"action": "keys", "combo": "f5"}
        self.assertEqual(self.hands.act([step])["error"], self.busy)
        self.assertTrue(self.hands.act([step], by_user=True)["ok"])

    def test_a_risky_click_asks_once_per_yes(self):
        self.controls = [control("Send")]
        click = {"action": "click", "x": 5, "y": 5}
        self.hands.grant()
        self.assertTrue(self.hands.act([click])["ok"])
        self.desk.confirm.assert_not_called()
        self.answer = {"answer": "no", "said": "not yet"}
        self.assertIn("not yet", self.hands.act([click])["error"])

    def test_enter_in_a_terminal(self):
        self.open = [window("~", "org.kde.konsole")]
        enter = {"action": "keys", "combo": "enter"}
        for steps, questions in (
            ([{"action": "type", "text": "ls"}, enter], 0),
            ([{"action": "type", "text": "rm x"}, enter], 1),
            ([{"action": "keys", "combo": "up"}, enter], 1),
            ([{"action": "keys", "combo": "up"}, {"action": "type", "text": " "}, enter], 1),
            ([{"action": "keys", "combo": "up"}, {"action": "keys", "combo": "ctrl+c"}, enter], 0),
        ):
            with self.subTest(steps):
                self.desk.confirm.reset_mock()
                self.hands.act(steps)
                self.assertEqual(self.desk.confirm.call_count, questions)

    def test_enter_in_a_chat_or_on_a_focused_button(self):
        self.controls = [control("Delete", focused=True)]
        self.hands.act([{"action": "keys", "combo": "Enter"}])
        self.assertIn("Delete", self.desk.confirm.call_args.args[0])
        self.open = [window("Anna", "org.signal.Signal")]
        self.hands.act([{"action": "type", "text": "hi", "press_enter": True}])
        self.assertEqual(self.desk.confirm.call_args.kwargs["detail"], "hi")

    def test_a_control_by_its_name(self):
        self.controls = [
            control("Save"),
            control("Save as template", x=100),
            control("Search", "entry", y=50, edit=True),
        ]
        self.assertEqual(self.hands.click_on("save")["name"], "Save")
        self.assertEqual(self.hands.click_on("search", role="field")["name"], "Search")
        self.assertRaises(Refused, self.hands.click_on, "search", role="button")
        self.assertRaises(Refused, self.hands.click_on, "…")

    def test_a_link_and_the_picture_in_it_are_one(self):
        self.controls = [control("Home", "link", w=100, h=100), control("Home", "icon", x=10, y=10)]
        self.assertEqual(self.hands.list_controls()["total"], 1)

    def test_repeats_are_the_namesakes_in_the_same_place(self):
        random = Random(1)
        controls = [
            control(
                random.choice(("", "Save", "save")),
                x=random.randrange(200),
                y=random.randrange(100),
                w=random.randrange(60),
                h=random.randrange(30),
            )
            for _ in range(500)
        ]
        kept = []
        for one in controls:
            if not any(
                one["name"] == other["name"]
                and (contains(one, *center(other)) or contains(other, *center(one)))
                for other in kept
            ):
                kept.append(one)
        self.assertEqual(targets.without_repeats(controls), kept)

    def test_several_that_match(self):
        self.controls = [control("Edit", x=0), control("Edit", x=300), control("Edit", x=600, disabled=True)]
        with self.assertRaises(Refused) as caught:
            self.hands.click_on("edit")
        self.assertIn("2. button “Edit” (left 162,5)", str(caught.exception))
        self.assertEqual(self.hands.click_on("edit", nth=2)["x"], 300)
        self.assertRaises(Refused, self.hands.click_on, "edit", nth=3)
        self.assertRaises(Refused, self.hands.click_on, "edit", nth=4)

    def test_a_name_that_is_not_there_brings_the_closest_first(self):
        others = [control(f"Tab {number}") for number in range(40)]
        refusal = targets.not_found("Export", "Kate", [*others, control("Extract…"), control("Expert mode")])
        listed = str(refusal).split("Among others it has: ")[1].split(", ")
        self.assertEqual({*listed[:2]}, {"“Extract…”", "“Expert mode”"})

    def test_a_number_chooses_from_the_list_of_poor_matches(self):
        self.controls = [
            control("Save all the open documents now"),
            control("Save as a new template file", x=200),
        ]
        self.assertRaises(Refused, self.hands.click_on, "save")
        self.assertEqual(self.hands.click_on("save", nth=2)["x"], 200)


if __name__ == "__main__":
    unittest.main()
