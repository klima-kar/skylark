"""The settings window, drawn off screen on settings of its own: python3 -m unittest discover -s tests"""

import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

os.environ["QT_QPA_PLATFORM"] = "offscreen"
sys.path.insert(0, str(Path(__file__).parent.parent))
try:
    from PyQt6 import sip
    from PyQt6.QtCore import QElapsedTimer, QEventLoop, Qt, qInstallMessageHandler
    from PyQt6.QtGui import QGuiApplication
    from PyQt6.QtQuick import QQuickItem, QQuickWindow
    from PyQt6.QtTest import QTest
except ImportError as ex:
    raise unittest.SkipTest(str(ex))
from skylark import languages
from skylark import paths
from skylark import config  # noqa: E402
from skylark.setup import doctor  # noqa: E402
from skylark import i18n  # noqa: E402
from skylark.settings import window  # noqa: E402

PAGES = ("start", "dictation", "model", "assistant", "voice", "screen", "memory", "health")


class Settings(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QGuiApplication.instance() or QGuiApplication(["test"])
        cls.warnings: list[str] = []
        qInstallMessageHandler(lambda _t, _c, text: cls.warnings.append(text))
        cls.addClassCleanup(qInstallMessageHandler, None)

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.sent: list[dict] = []
        self.fetched: list[str] = []
        self.solaar, self.button = False, ""
        shutil.copy(config.EXAMPLE, self.tmp / "config.toml")
        voices = self.tmp / "voices"
        voices.mkdir()
        (voices / "en_US-lessac-medium.onnx").touch()

        def answer(msg, timeout=2.0):
            self.sent.append(msg)
            return {"ok": True, "state": "asleep"}

        def fetch_voice(name):
            self.fetched.append(name)
            (voices / f"{name}.onnx").touch()

        for target, name, value in (
                (config, "CONFIG_FILE", self.tmp / "config.toml"), (config, "CONFIG_DIR", self.tmp), (config, "VOICES_DIR", voices),
                (config, "HISTORY_FILE", self.tmp / "history.jsonl"), (window, "send", answer), (window.fetch, "voice", fetch_voice),
                (window.audio, "microphones", lambda: [("mic.usb", "USB microphone")]), (window.t3, "providers", lambda: []),
                (window.mouse, "installed", lambda: self.solaar), (window.mouse, "button", lambda: self.button),
                (window.mouse, "buttons", lambda: [("MX Vertical", "DPI Switch")]), (window.mouse, "connect", self.connect),
                (window.mouse, "disconnect", lambda: setattr(self, "button", "")),
                (doctor, "run", lambda: [doctor.Check("core", i18n.tr("System packages"), "ok")])):
            p = mock.patch.object(target, name, value)
            p.start()
            self.addCleanup(p.stop)
        self.addCleanup(i18n.use, i18n.current())
        config.write("ui_language", "en")
        config.write("assistant_project", str(self.tmp))
        self.warnings.clear()
        self.engine, self.back = window.engine("start")
        self.addCleanup(self.close)
        self.assertTrue(self.engine.rootObjects(), self.warnings)
        self.win = sip.cast(self.engine.rootObjects()[0], QQuickWindow)
        self.wait(200)

    def connect(self, _device, key):
        self.button = key

    def close(self):
        self.back._poll.stop()
        self.back.set("ui_language", "en")  # takes the translation out of the application
        self.win.close()
        self.engine.deleteLater()
        self.wait(50)

    def wait(self, ms: int, until=lambda: False) -> None:
        t = QElapsedTimer()
        t.start()
        while t.elapsed() < ms and not until():
            self.app.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 20)

    def items(self) -> list[QQuickItem]:
        def below(item):
            yield item
            for child in item.childItems():
                if child.isVisible():
                    yield from below(child)
        return list(below(self.win.contentItem()))

    def texts(self) -> set[str]:
        return {t for i in self.items() if isinstance(t := i.property("text"), str) and t}

    def test_every_page_in_every_language(self):
        for code in languages.available():
            self.back.set("ui_language", code)  # while the window is open
            for page in PAGES:
                self.win.setProperty("page", page)
                self.wait(150)
                with self.subTest(f"{code} {page}"):
                    self.assertEqual(self.warnings, [])
                    shown = self.texts()
                    self.assertGreater(len(shown), 8)
                    if code != "en":
                        words = languages.messages(code)
                        self.assertEqual({t for t in shown if t in words and words[t] != t and t not in words.values()}, set())

    def test_solaar_shows_only_when_there_is_one(self):
        self.win.setProperty("page", "dictation")
        self.wait(200)
        self.assertIn("Any mouse", self.texts())
        self.assertNotIn("Logitech through Solaar", self.texts())
        self.solaar = True
        self.back.listsChanged.emit()
        self.wait(100)
        self.assertIn("Logitech through Solaar", self.texts())
        self.assertNotIn("This key held together with the mouse button.", self.texts())  # Ctrl and Shift mean something only with such a button
        self.back.findButtons()
        self.wait(2000, lambda: self.back.mouse["found"] and not self.back.busy)
        self.assertEqual(self.back.mouse["found"], [{"id": "MX Vertical\nDPI Switch", "label": "DPI Switch · MX Vertical"}])
        self.back.useButton("MX Vertical\nDPI Switch")
        self.wait(2000, lambda: self.back.mouse["button"] and not self.back.busy)
        self.wait(100)
        self.assertTrue({"You hold “DPI Switch” and speak.", "Disconnect", "This key held together with the mouse button."} <= self.texts(), self.texts())
        self.back.useButton("")
        self.wait(2000, lambda: not self.back.mouse["button"] and not self.back.busy)
        self.assertEqual((self.button, self.warnings), ("", []))

    def test_the_language_and_the_voice(self):
        self.assertEqual(self.back.voice["name"], "en_US-lessac-medium")
        self.back.set("language", "pl")
        self.wait(3000, lambda: self.back.voice["installed"])
        self.wait(400)
        self.assertEqual(self.fetched, ["pl_PL-justyna_wg_glos-medium"])
        self.assertEqual((self.back.voice["id"], self.back.voice["name"], self.back.cfg.tts_voice), ("", "pl_PL-justyna_wg_glos-medium", ""))
        # A voice of one's own is kept until another language is spoken.
        self.back.pickVoice("pl_PL-justyna_wg_glos-medium")
        self.back.set("ui_language", "pl")
        self.assertEqual(self.back.cfg.tts_voice, "pl_PL-justyna_wg_glos-medium")
        self.back.set("language", "en")
        self.assertEqual((self.back.cfg.tts_voice, self.back.voice["name"]), ("", "en_US-lessac-medium"))
        self.assertEqual(config.load()[0].tts_voice, "")

    def test_a_shortcut(self):
        self.win.setProperty("page", "dictation")
        self.wait(200)
        self.win.requestActivate()
        box = next(i for i in self.items() if i.metaObject().className().startswith("KeyCap")).childItems()[-1]
        box = next(i for i in [box, *box.parentItem().childItems()] if i.property("recording") is not None)
        box.forceActiveFocus()
        QTest.keyClick(self.win, Qt.Key.Key_K, Qt.KeyboardModifier.MetaModifier)
        self.assertEqual(self.back.cfg.shortcut_dictate, "Meta+Alt+Space")  # not asked yet
        QTest.keyClick(self.win, Qt.Key.Key_Return)
        self.assertTrue(box.property("recording"))
        QTest.keyClick(self.win, Qt.Key.Key_K, Qt.KeyboardModifier.MetaModifier)
        self.assertFalse(box.property("recording"))
        self.assertEqual(config.load()[0].shortcut_dictate, "Meta+K")
        self.wait(1000, lambda: sum(m["cmd"] == "record_keys" for m in self.sent) == 2)
        self.assertEqual([m["on"] for m in self.sent if m["cmd"] == "record_keys"], [True, False])

    def test_names_of_languages(self):
        self.assertEqual([v for v in window.LANGUAGES.values() if v not in languages.messages("pl")], [])

    def test_the_memory(self):
        self.back.putMemory(-1, "the server is Atlas")
        self.back.putMemory(-1, "the car is red")
        self.back.putMemory(0, "the server is Atlas")
        self.assertEqual(self.back.memory, ["the server is Atlas", "the car is red"])
        self.back.putMemory(1, "")
        self.assertEqual(self.back.memory, ["the server is Atlas"])
        self.back.putPlace("", "Home", "home.example")
        self.back.putPlace("Home", "House", "home.example")
        self.assertEqual(config.load()[0].places, {"House": "https://home.example"})

    def test_a_change_from_outside(self):
        config.write("ui_language", "pl")
        os.utime(paths.CONFIG_FILE, (1, 1))
        self.back.poll()
        self.assertEqual(self.win.property("title"), i18n.tr_in("pl", "{name}: settings", name=self.back.name))


if __name__ == "__main__":
    unittest.main()
