import re
import sys
import unittest
from collections.abc import Iterator
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest import mock

sys.path.insert(0, str(Path(__file__).parent.parent))

from skylark import languages
from skylark.commands import media_players, open_commands
from skylark.commands.clock import spoken_date, spoken_span, spoken_time
from skylark.commands.intents import BUILDERS_BY_PRECEDENCE
from skylark.commands.media_players import MediaPlayers
from skylark.commands.numbers import number
from skylark.commands.parser import parse, plain, routine_name
from skylark.commands.runner import Runner
from skylark.config import Config
from skylark.desktop.errors import Ambiguous, DeskError
from skylark.matching import same_name
from tests.fake_desktop import window
from tests.temporary import InTemporaryFolder

POLISH = {
    "Stop.": {"do": "stop"},
    "Przestań mówić": {"do": "stop"},
    "Dobra, wystarczy.": {"do": "stop"},
    "Przewiń w dół": {"do": "scroll", "amount": 8},
    "Przescrolluj trochę niżej.": {"do": "scroll", "amount": 4},
    "Niżej": {"do": "scroll", "amount": 8},
    "Przewiń mocno w górę": {"do": "scroll", "amount": -20},
    "Zjedź na sam dół": {"do": "scroll", "amount": 150},
    "Przewiń na początek strony": {"do": "scroll", "amount": -150},
    "Zmaksymalizuj to okno": {"do": "window", "query": "active", "action": "maximize"},
    "Zamknij okno": {"do": "window", "query": "active", "action": "close"},
    "Daj Firefoksa na prawy ekran i zmaksymalizuj.": {
        "do": "window",
        "query": "Firefoksa",
        "action": "maximize",
        "monitor": "right",
    },
    "Przenieś to okno na lewy monitor": {
        "do": "window",
        "query": "active",
        "action": "move",
        "monitor": "left",
    },
    "Zamknij kartę": {"do": "tab", "combo": "ctrl+w"},
    "Odśwież stronę": {"do": "tab", "combo": "f5"},
    "Głośniej!": {"do": "volume", "delta": 10},
    "Głośność na trzydzieści procent": {"do": "volume", "level": 30},
    "Ustaw głośność na 45%": {"do": "volume", "level": 45},
    "Zatrzymaj film": {"do": "media", "what": "Pause"},
    "Następny utwór": {"do": "media", "what": "Next"},
    "Pokaż numery": {"do": "numbers"},
    "Kliknij numer dwadzieścia pięć": {"do": "number", "n": 25},
    "Numer 7": {"do": "number", "n": 7},
    "Kliknij Dodaj do koszyka": {"do": "click", "name": "Dodaj do koszyka"},
    "Kliknij Kup teraz": {"do": "click", "name": "Kup teraz"},
    "Przewiń w dół, proszę": {"do": "scroll", "amount": 8},
    "Kliknij w przycisk Wyślij": {"do": "click", "name": "Wyślij", "kind": "button"},
    "Kliknij pole Szukaj": {"do": "click", "name": "Szukaj", "kind": "field"},
    "Zatrzymaj się!": {"do": "stop"},
    "Podnieś głośność": {"do": "volume", "delta": 10},
    "Ścisz o dwadzieścia procent": {"do": "volume", "delta": -20},
    "Zapamiętaj, że serwer nazywa się Atlas": {"do": "remember", "text": "serwer nazywa się Atlas"},
    "Zapamiętaj układ okien jako praca": {"do": "save_routine", "name": "praca"},
    "Która godzina?": {"do": "time"},
    "Jaki dzisiaj jest dzień?": {"do": "date"},
    "Ustaw minutnik na 5 minut": {"do": "remind", "seconds": 300, "text": ""},
    "Przypomnij mi za dziesięć minut, żeby wyjąć pizzę": {
        "do": "remind",
        "seconds": 600,
        "text": "wyjąć pizzę",
    },
    "Przypomnij mi za godzinę o spotkaniu": {"do": "remind", "seconds": 3600, "text": "spotkaniu"},
    "Przypomnij mi za pół godziny o praniu": {"do": "remind", "seconds": 1800, "text": "praniu"},
    "Otwórz kalkulator na lewym ekranie": {
        "do": "open",
        "query": "kalkulator",
        "monitor": "left",
        "page": False,
    },
    "Wejdź na YouTube": {"do": "open", "query": "YouTube", "monitor": None, "page": True},
    "Przełącz na Firefoxa": {"do": "show", "query": "Firefoxa", "monitor": None},
    "Wygoogluj pogoda we Wrocławiu": {"do": "search", "where": "web", "query": "pogoda we Wrocławiu"},
    "Na lewą połowę ekranu": {"do": "window", "query": "active", "action": "left_half"},
}
ENGLISH = {
    "Scroll down": {"do": "scroll", "amount": 8},
    "Scroll down a little bit.": {"do": "scroll", "amount": 4},
    "A little higher": {"do": "scroll", "amount": -4},
    "Scroll to the bottom of the page": {"do": "scroll", "amount": 150},
    "Stop talking.": {"do": "stop"},
    "Never mind": {"do": "stop"},
    "Make it full screen": {"do": "window", "query": "active", "action": "fullscreen"},
    "Move Firefox to the right screen and maximize it": {
        "do": "window",
        "query": "Firefox",
        "action": "maximize",
        "monitor": "right",
    },
    "Close this tab": {"do": "tab", "combo": "ctrl+w"},
    "Can you open Steam, please?": {"do": "open", "query": "Steam", "monitor": None, "page": False},
    "Go to YouTube": {"do": "open", "query": "YouTube", "monitor": None, "page": True},
    "Set the volume to 45%": {"do": "volume", "level": 45},
    "Click the save button": {"do": "click", "name": "save", "kind": "button"},
    "Click number 25": {"do": "number", "n": 25},
    "What time is it?": {"do": "time"},
    "Set a timer for half an hour": {"do": "remind", "seconds": 1800, "text": ""},
    "Remind me in 10 minutes to take the pizza out": {
        "do": "remind",
        "seconds": 600,
        "text": "take the pizza out",
    },
    "Remember that the server is called Atlas": {"do": "remember", "text": "the server is called Atlas"},
}
FOR_THE_ASSISTANT = (
    "Zapamiętaj to jako poranny zestaw",
    "Otwórz pocztę i sprawdź, czy coś przyszło",
    "Ile mam wolnego miejsca na dysku?",
    "Przewiń w dół i przeczytaj mi ostatni komentarz",
    "Zamknij wszystkie okna, które nic nie robią",
    "W projekcie sklep dodaj eksport zamówień",
    "Nie, na prawy ekran",
    "Kliknij to, co jest po prawej, a potem zapisz",
    "Open my mail and check for new messages",
    "How much space is left on the disk?",
    "Show me how to install it",
    "Close all windows that do nothing",
    "Go to the project shop and add an export",
)

FREE_SLOTS = {"name", "text", "number", "percentage", "duration"}
RULES_WITHOUT_INTENT = {"control", "routine"}


class Parser(unittest.TestCase):
    def test_simple_commands(self):
        for said, intent in (POLISH | ENGLISH).items():
            with self.subTest(said):
                self.assertEqual(parse(said), intent)

    def test_steps_questions_and_wishes_are_for_the_assistant(self):
        for said in FOR_THE_ASSISTANT:
            with self.subTest(said):
                self.assertIsNone(parse(said))

    def test_a_short_name_is_not_mistaken_for_a_part_of_another_word(self):
        self.assertEqual(parse("Open R on the right screen")["query"], "R")
        self.assertEqual(parse("Remind me to R in an hour")["text"], "R")

    def test_a_name_keeps_its_spelling(self):
        self.assertEqual(parse("Otwórz Żółtą Łódź")["query"], "Żółtą Łódź")

    def test_languages_mix(self):
        self.assertEqual(parse("Otwórz Steam on the left screen")["monitor"], "left")

    def test_the_name_of_a_routine(self):
        self.assertEqual(plain(routine_name("Uruchom zestaw poranny")), "poranny")
        self.assertEqual(plain(routine_name("Start my work routine")), "work routine")
        self.assertEqual(routine_name("Poranny"), "Poranny")

    def test_a_routine_may_start_with_a_filler(self):
        self.assertEqual(plain(routine_name("Uruchom Dobra noc")), plain("Dobra noc"))


class Numbers(unittest.TestCase):
    def test_spoken_numbers(self):
        numbers = {"siódemka": 7, "sto dwadzieścia": 120, "42": 42, "piętnaście": 15, "twenty five": 25}
        for said, value in numbers.items():
            self.assertEqual(number(said), value, said)
        for said in ("kot", "five twenty", ""):
            self.assertIsNone(number(said), said)


class Names(unittest.TestCase):
    def test_inflected_and_split(self):
        for said, name in (
            ("firefoksa", "Firefox"),
            ("kalkulatora", "Kalkulator"),
            ("steama", "Steam"),
            ("you tube", "YouTube"),
            ("discorda", "Discord"),
            ("home assistanta", "Home Assistant"),
        ):
            self.assertTrue(same_name(said, name), said)

    def test_only_similar(self):
        for said, name in (("mapy", "Mail"), ("poczta", "Pogoda"), ("firma", "Firefox"), ("steam", "Stream")):
            self.assertFalse(same_name(said, name), said)


class Clock(unittest.TestCase):
    def test_time(self):
        for hour, minute, english, polish in (
            (0, 0, "It is 00:00.", "Jest północ."),
            (0, 5, "It is 00:05.", "Jest zero zero 5."),
            (9, 0, "It is 09:00.", "Jest dziewiąta."),
            (21, 7, "It is 21:07.", "Jest dwudziesta pierwsza zero 7."),
            (14, 30, "It is 14:30.", "Jest czternasta 30."),
        ):
            moment = datetime(2026, 5, 1, hour, minute)
            self.assertEqual((spoken_time(moment, "en"), spoken_time(moment, "pl")), (english, polish))

    def test_date(self):
        moment = datetime(2026, 12, 22)
        self.assertEqual(spoken_date(moment, "en"), "Today is Tuesday, December 22.")
        self.assertEqual(spoken_date(moment, "pl"), "Dziś jest wtorek, dwudziesty drugi grudnia.")

    def test_span(self):
        for seconds, english, polish in (
            (60, "1 minute", "minutę"),
            (180, "3 minutes", "3 minuty"),
            (720, "12 minutes", "12 minut"),
            (7200, "2 hours", "2 godziny"),
            (45, "45 seconds", "45 sekund"),
        ):
            self.assertEqual((spoken_span(seconds, "en"), spoken_span(seconds, "pl")), (english, polish))

    def test_a_language_without_a_clock_speaks_english(self):
        self.assertEqual(spoken_span(60, "de"), "1 minute")


class Vocabularies(unittest.TestCase):
    def setUp(self):
        self.vocabularies = languages.every("commands").values()

    def test_every_slot_is_defined_and_used(self):
        defined = {name for vocabulary in self.vocabularies for name in vocabulary["words"]}
        texts = [
            text
            for vocabulary in self.vocabularies
            for text in _texts([vocabulary["words"], vocabulary["patterns"]])
        ]
        used = {slot for text in texts for slot in re.findall(r"\{(\w+)\}", text)}
        self.assertEqual(used - FREE_SLOTS, defined)

    def test_every_rule_builds_an_intent(self):
        rules = {rule for vocabulary in self.vocabularies for rule in vocabulary["patterns"]}
        self.assertEqual(rules - RULES_WITHOUT_INTENT, set(BUILDERS_BY_PRECEDENCE))


class RunnerCase(InTemporaryFolder):
    def setUp(self):
        super().setUp()
        self.windows = [window("Maps", "firefox"), window("notes.txt", "kate", active=False)]
        self.desk = mock.Mock()
        self.desk.locked.return_value = False
        self.desk.windows.list.side_effect = lambda: self.windows
        self.desk.window.return_value = {"window": None}
        self.desk.cursor.return_value = {"monitor": "left", "x": 5, "y": 6}
        self.hands = mock.Mock(numbers_shown=False)
        self.hands.act.return_value = {"ok": True}
        self.host = mock.Mock()
        self.host.routines.all.return_value = {"Dobra noc": [], "work": []}
        self.config = Config(ui_language="en")
        self.runner = Runner(self.desk, self.hands, self.config, self.host)

    def say(self, text: str) -> Any:
        return self.runner.run(self.runner.understand(text))


class Understanding(RunnerCase):
    def test_a_routine_by_its_name(self):
        for said in ("Dobra noc", "Uruchom Dobra noc"):
            self.assertEqual(self.runner.understand(said), {"do": "routine", "name": "Dobra noc"})

    def test_a_bare_number_only_when_numbers_are_shown(self):
        self.assertIsNone(self.runner.understand("Trzy"))
        self.hands.numbers_shown = True
        self.assertEqual(self.runner.understand("Trzy"), {"do": "number", "n": 3})

    def test_again_repeats_the_last_command_for_a_while(self):
        self.assertIsNone(self.runner.understand("Again"))
        self.say("Scroll up")
        self.assertEqual(self.runner.understand("Again"), {"do": "scroll", "amount": -8})
        with mock.patch("skylark.commands.runner.time.monotonic", return_value=float("inf")):
            self.assertIsNone(self.runner.understand("Again"))


class Running(RunnerCase):
    def test_every_intent_has_a_handler(self):
        intents = {intent["do"] for intent in (POLISH | ENGLISH).values()} - {"stop"}
        self.assertLessEqual(intents, set(self.runner._handlers))

    def test_nothing_on_a_locked_screen(self):
        self.desk.locked.return_value = True
        self.assertFalse(self.say("Scroll down").ok)
        self.hands.act.assert_not_called()

    def test_scrolls_under_the_pointer(self):
        self.assertEqual(self.say("Scroll down").show, "Down")
        step = {"action": "scroll", "monitor": "left", "x": 5, "y": 6, "amount": 8}
        self.hands.act.assert_called_once_with([step], by_user=True)

    def test_moves_a_named_window(self):
        done = self.say("Move kate to the right screen")
        self.desk.window.assert_called_once_with("notes.txt", "move", "right")
        self.assertEqual((done.show, done.note), ("Moved: notes.txt", "window “notes.txt”: move to right"))

    def test_does_not_close_a_browser_for_one_of_its_pages(self):
        self.assertIsNone(self.say("Close Maps"))
        self.assertIsNotNone(self.say("Close Firefox"))

    def test_a_window_that_stays_open_is_reported(self):
        self.desk.window.return_value = {"window": window("Save changes?")}
        self.assertFalse(self.say("Close Kate").ok)

    def test_tabs_only_in_a_browser(self):
        self.assertEqual(self.say("New tab").show, "New tab")
        self.windows = [window("notes.txt", "kate")]
        self.assertIsNone(self.say("New tab"))

    def test_several_controls_get_numbers(self):
        self.hands.click_on.side_effect = Ambiguous("two", window(), [])
        self.hands.show_numbers.return_value = 2
        self.assertEqual(self.say("Click Save").say, "2 match. Say the number.")

    def test_what_fails_goes_to_the_assistant(self):
        self.desk.window.side_effect = DeskError("no")
        self.assertIsNone(self.say("Close Kate"))

    def test_reminder_is_confirmed_aloud_only_on_a_locked_screen(self):
        self.assertEqual(self.say("Set a timer for 5 minutes").show, "In 5 minutes: time is up")
        self.assertEqual(self.say("Set a timer for 5 minutes").say, "")
        self.desk.locked.return_value = True
        self.assertNotEqual(self.say("Set a timer for 5 minutes").say, "")


class Opening(RunnerCase):
    def setUp(self):
        super().setUp()
        self.replace(open_commands, "find_apps", lambda *_: [])

    def found(self, *pages: tuple[float, str]) -> None:
        self.desk.pages.find.return_value = [
            {"score": score, "title": "wiki", "url": address} for score, address in pages
        ]

    def test_an_application_comes_first(self):
        kate = SimpleNamespace(id="kate", name="Kate")
        self.replace(open_commands, "find_apps", lambda *_: [(1.0, kate)])
        self.desk.open_app.return_value = {"app": "Kate", "window": window()}
        self.assertEqual(self.say("Open Kate").show, "Opened: Kate")

    def test_a_page_that_is_surely_meant(self):
        self.found((1.0, "http://a.example/1"), (0.99, "http://a.example/2"), (0.9, "http://b.example"))
        self.assertEqual(self.say("Open wiki").show, "Opened: wiki")
        self.desk.open_url.assert_called_once_with("http://a.example/1")

    def test_two_sites_with_one_name_are_for_the_assistant(self):
        self.found((1.0, "http://a.example"), (0.98, "http://b.example"))
        self.assertIsNone(self.say("Open wiki"))
        self.desk.open_url.assert_not_called()

    def test_the_search_engine_is_a_setting(self):
        for engine, address in (
            ("google", "https://www.google.com/search?q=a+b"),
            ("duckduckgo", "https://duckduckgo.com/?q=a+b"),
            ("https://search.example/?s=", "https://search.example/?s=a+b"),
        ):
            self.config.search_engine = engine
            self.say("Search the web for a b")
            self.desk.open_url.assert_called_with(address)
        self.say("Search youtube for a b")
        self.desk.open_url.assert_called_with("https://www.youtube.com/results?search_query=a+b")


class Players(unittest.TestCase):
    def setUp(self):
        self.statuses = {
            "phone.kdeconnect": "Playing",
            "video": "Playing",
            "music": "Paused",
            "playerctld": "Playing",
        }
        self.sent = []
        patch = mock.patch.object(media_players, "_call", self.call)
        patch.start()
        self.addCleanup(patch.stop)

    def call(self, service: str, _path: str, _interface: str, method: str, *_arguments: str) -> list:
        prefix = "org.mpris.MediaPlayer2."
        if method == "ListNames":
            return [[prefix + name for name in self.statuses]]
        name = service.removeprefix(prefix)
        if method == "Get":
            return [self.statuses[name]]
        self.sent.append((name, method))
        self.statuses[name] = {"Pause": "Paused", "Play": "Playing"}.get(method, self.statuses[name])
        return []

    def test_the_player_paused_here_plays_again(self):
        players = MediaPlayers()
        self.assertTrue(players.send("Pause"))
        self.assertTrue(players.send("Play"))
        self.assertEqual(self.sent, [("video", "Pause"), ("video", "Play")])

    def test_nothing_to_play(self):
        self.statuses = {"playerctld": "Playing"}
        self.assertFalse(MediaPlayers().send("Pause"))


def _texts(value: Any) -> Iterator[str]:
    if isinstance(value, str):
        yield value
        return
    for item in value.values() if isinstance(value, dict) else value:
        yield from _texts(item)


if __name__ == "__main__":
    unittest.main()
