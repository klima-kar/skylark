import random
import sys
import unittest
from difflib import SequenceMatcher
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from skylark import matching


class Score(unittest.TestCase):
    def test_every_kind_of_likeness(self):
        title = matching.Text("Żółta Łódź: kalendarz spotkań")
        for query, expected in {
            "łódź": 1.0,
            "żółta kalendarz": 1.0,
            "kalen": 0.85,
            "zoltalodz": 0.85,
            "żółta łódź kalendaz spotkan": 0.85,
            "spotkaniu": 0.65,
            "lendarz": 0.6,
            "kalemdarz": 0.6,
            "kalemdarz nowy": 0.3,
            "ł": 0.0,
            "!": 0.0,
        }.items():
            with self.subTest(query):
                self.assertAlmostEqual(matching.score(query, title), expected)
                self.assertEqual(matching.score(matching.Text(query), title), matching.score(query, title))
        self.assertEqual(matching.score("kalemdarz", title, fuzzy=False), 0.0)
        self.assertEqual(matching.score("kalendarz", ""), 0.0)

    def test_quick_rejections_never_change_the_answer(self):
        chance = random.Random(1)
        answers = set()
        for _ in range(5000):
            said = "".join(chance.choices("abcde", k=chance.randint(5, 12)))
            own = "".join(char for char in said if chance.random() < 0.9) + chance.choice(("", "a", "xy"))
            for least in (0.8, 0.85):
                plain = SequenceMatcher(None, said, own).ratio() >= least
                self.assertEqual(matching._alike(said, own, least), plain, (said, own, least))
                answers.add(plain)
        self.assertEqual(answers, {True, False})


if __name__ == "__main__":
    unittest.main()
