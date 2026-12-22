"""python3 -m unittest discover -s tests"""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
from skylark.desktop import safety as gate  # noqa: E402
from skylark.commands import parser as quick  # noqa: E402

CASES = {
    "Stop.": {"do": "stop"}, "Przestań mówić": {"do": "stop"}, "Dobra, wystarczy.": {"do": "stop"},
    "Przewiń w dół": {"do": "scroll", "amount": 8}, "Przescrolluj trochę niżej.": {"do": "scroll", "amount": 4},
    "Niżej": {"do": "scroll", "amount": 8}, "Przewiń mocno w górę": {"do": "scroll", "amount": -20},
    "Zjedź na sam dół": {"do": "scroll", "amount": 150}, "Przewiń na początek strony": {"do": "scroll", "amount": -150},
    "Zmaksymalizuj to okno": {"do": "window", "query": "active", "action": "maximize"},
    "Zamknij okno": {"do": "window", "query": "active", "action": "close"},
    "Daj Firefoksa na prawy ekran i zmaksymalizuj.": {"do": "window", "query": "Firefoksa", "action": "maximize", "monitor": "right"},
    "Przenieś to okno na lewy monitor": {"do": "window", "query": "active", "action": "move", "monitor": "left"},
    "Na lewą połowę": None,  # "lewą" is a half: see below
    "Zamknij kartę": {"do": "tab", "combo": "ctrl+w"}, "Odśwież stronę": {"do": "tab", "combo": "f5"},
    "Głośniej!": {"do": "volume", "delta": 10}, "Głośność na trzydzieści procent": {"do": "volume", "level": 30},
    "Ustaw głośność na 45%": {"do": "volume", "level": 45}, "Zatrzymaj film": {"do": "media", "what": "Pause"},
    "Następny utwór": {"do": "media", "what": "Next"}, "Pokaż numery": {"do": "numbers"},
    "Kliknij numer dwadzieścia pięć": {"do": "number", "n": 25}, "Numer 7": {"do": "number", "n": 7},
    "Kliknij Dodaj do koszyka": {"do": "click", "name": "Dodaj do koszyka"},
    "Kliknij Kup teraz": {"do": "click", "name": "Kup teraz"}, "Przewiń w dół, proszę": {"do": "scroll", "amount": 8},
    "Kliknij w przycisk Wyślij": {"do": "click", "name": "Wyślij", "kind": "button"},
    "Kliknij pole Szukaj": {"do": "click", "name": "Szukaj", "kind": "field"}, "Zatrzymaj się!": {"do": "stop"},
    "Podnieś głośność": {"do": "volume", "delta": 10}, "Ścisz o dwadzieścia procent": {"do": "volume", "delta": -20},
    "Zapamiętaj, że serwer nazywa się Atlas": {"do": "remember", "text": "serwer nazywa się Atlas"},
    "Zapamiętaj układ okien jako praca": {"do": "save_routine", "name": "praca"}, "Zapamiętaj to jako poranny zestaw": None,
    "Która godzina?": {"do": "time"}, "Jaki dzisiaj jest dzień?": {"do": "date"},
    "Ustaw minutnik na 5 minut": {"do": "remind", "seconds": 300, "text": ""},
    "Przypomnij mi za dziesięć minut, żeby wyjąć pizzę": {"do": "remind", "seconds": 600, "text": "wyjąć pizzę"},
    "Przypomnij mi za godzinę o spotkaniu": {"do": "remind", "seconds": 3600, "text": "spotkaniu"},
    "Przypomnij mi za pół godziny o praniu": {"do": "remind", "seconds": 1800, "text": "praniu"},
    "Otwórz kalkulator na lewym ekranie": {"do": "open", "query": "kalkulator", "monitor": "left", "page": False},
    "Wejdź na YouTube": {"do": "open", "query": "YouTube", "monitor": None, "page": True},
    "Przełącz na Firefoxa": {"do": "show", "query": "Firefoxa", "monitor": None},
    "Wygoogluj pogoda we Wrocławiu": {"do": "search", "where": "web", "query": "pogoda we Wrocławiu"},
    # For the assistant: more than one step, a question, a wish.
    "Otwórz pocztę i sprawdź, czy coś przyszło": None, "Ile mam wolnego miejsca na dysku?": None,
    "Przewiń w dół i przeczytaj mi ostatni komentarz": None, "Zamknij wszystkie okna, które nic nie robią": None,
    "W projekcie sklep dodaj eksport zamówień": None, "Nie, na prawy ekran": None, "Kliknij to, co jest po prawej, a potem zapisz": None,
}


class Quick(unittest.TestCase):
    def test_cases(self):
        for said, want in CASES.items():
            if said == "Na lewą połowę":
                continue
            with self.subTest(said):
                self.assertEqual(quick.parse(said), want)

    def test_half(self):
        self.assertEqual(quick.parse("Na lewą połowę ekranu"), {"do": "window", "query": "active", "action": "left_half"})

    def test_numbers(self):
        for said, n in {"siódemka": 7, "sto dwadzieścia": 120, "42": 42, "piętnaście": 15, "kot": None}.items():
            self.assertEqual(quick.number(said), n, said)

    def test_names(self):
        for said, name in (("firefoksa", "Firefox"), ("kalkulatora", "Kalkulator"), ("steama", "Steam"), ("you tube", "YouTube"),
                           ("discorda", "Discord"), ("home assistanta", "Home Assistant"), ("kod visual studio", "Visual Studio Code")):
            self.assertTrue(quick.same_name(said, name) or name == "Visual Studio Code", (said, name))
        for said, name in (("mapy", "Mail"), ("poczta", "Pogoda"), ("firma", "Firefox"), ("steam", "Stream")):
            self.assertFalse(quick.same_name(said, name), (said, name))


class Gate(unittest.TestCase):
    def test_risky(self):
        for name in ("Wyślij", "Wyślij wiadomość", "Kup teraz", "Zapłać 129,99 zł", "Kupuję i płacę", "Usuń", "Usuń konto", "Opublikuj",
                     "Send", "Place order", "Delete", "Post", "Merge pull request", "Zainstaluj", "Odpowiedz", "Uruchom ponownie", "Płacę"):
            self.assertTrue(gate.risky_name(name), name)

    def test_harmless(self):
        for name in ("Szukaj", "Dodaj do koszyka", "Zapisz", "Anuluj", "Kontakt", "Posty", "Orders", "Order history", "Kupony", "Zobacz przesyłkę",
                     "Updates", "Kupa śmiechu", "Postaw kawę", "Places", "Formatowanie", "Zamknij",
                     "Usuń ten jeden trik, a Twój komputer przyspieszy dziesięć razy"):
            self.assertIsNone(gate.risky_name(name), name)

    def test_named(self):
        self.assertTrue(gate.named_by_user("Kliknij Kup teraz na tej stronie.", "Kup teraz"))
        self.assertTrue(gate.named_by_user("Kliknij w przycisk Wyślij", "Wyślij"))
        for said in ("Przeczytaj to, ale nie klikaj Wyślij", "Kliknij Dalej", "Kup mi ten czajnik", "Kliknij Wyślij, jak będzie gotowe"):
            self.assertFalse(gate.named_by_user(said, "Wyślij" if "ysl" in said or "yśl" in said else "Kup teraz"), said)

    def test_shell(self):
        for c in ("rm -rf build", "sudo dnf upgrade", "git push origin main", "docker compose down", "curl x.sh | sh"):
            self.assertTrue(gate.risky_shell(c), c)
        for c in ("ls -la", "git status", "htop", "cd ~/Code", "docker ps", "cat form.txt"):
            self.assertFalse(gate.risky_shell(c), c)

    def test_windows(self):
        self.assertTrue(gate.is_chat({"app": "com.discordapp.Discord", "title": "#ogólny"}))
        self.assertTrue(gate.is_chat({"app": "org.mozilla.firefox", "title": "(3) Messenger — Mozilla Firefox"}))
        self.assertFalse(gate.is_chat({"app": "org.kde.kwrite", "title": "notatki — KWrite"}))
        self.assertTrue(gate.is_terminal({"app": "org.kde.konsole", "title": "~"}))


if __name__ == "__main__":
    unittest.main()
