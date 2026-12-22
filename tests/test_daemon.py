"""What the tray shows after each dictation: python3 -m unittest discover -s tests"""

import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).parent.parent))
from skylark import languages
from skylark import i18n  # noqa: E402
from skylark.daemon.service import Daemon  # noqa: E402


class Tray(unittest.TestCase):
    def test_the_tooltip_after_a_dictation(self):
        self.addCleanup(i18n.use, i18n.current())
        for code in languages.available():
            i18n.use(code)
            for last, shown in (({"text": "Hello.", "backend": "gpu", "model": "large-v3", "wait_ms": 700}, "Hello."), ({"text": ""}, ""),
                                ({"error": "x"}, ""), (None, "")):
                me = SimpleNamespace(backend=SimpleNamespace(status=lambda: SimpleNamespace(note="")), headline=lambda: "Ready",
                                     recorder=None, last=last)
                self.assertIn(shown, Daemon.tooltip(me))
