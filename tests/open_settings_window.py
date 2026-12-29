import os
import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

os.environ["QT_QPA_PLATFORM"] = "offscreen"

from PyQt6 import sip
from PyQt6.QtCore import QElapsedTimer, QEventLoop, Qt, qInstallMessageHandler
from PyQt6.QtGui import QGuiApplication
from PyQt6.QtQuick import QQuickItem, QQuickWindow
from PyQt6.QtTest import QTest

from skylark import client, config, i18n, paths
from skylark.assistant import t3
from skylark.input import solaar
from skylark.settings import window
from skylark.setup import doctor, downloads
from skylark.speech import recorder
from tests.temporary import InTemporaryFolder

ENGLISH_VOICE = "en_US-lessac-medium"
NO_MODIFIER = Qt.KeyboardModifier.NoModifier
LOOKS_THE_SAME_WHEN_SETTLED = 6


class OpenSettingsWindow(InTemporaryFolder):
    @classmethod
    def setUpClass(cls) -> None:
        cls.application = QGuiApplication.instance() or QGuiApplication(["test"])
        cls.warnings: list[str] = []
        qInstallMessageHandler(lambda _type, _context, text: cls.warnings.append(text))
        cls.addClassCleanup(qInstallMessageHandler, None)

    def setUp(self) -> None:
        super().setUp()
        self.sent: list[dict[str, Any]] = []
        self.reply: dict[str, Any] | None = {"ok": True, "state": "asleep"}
        self.fetched: list[str] = []
        self.solaar_installed, self.solaar_button = False, ""
        self.voices = self.folder / "voices"
        self.voices.mkdir()
        (self.voices / f"{ENGLISH_VOICE}.onnx").touch()
        self.replace_files()
        self.replace_computer()
        config.write("ui_language", "en")
        config.write("shortcut_dictate", "Meta+Alt+Space")
        config.write("assistant_project", str(self.folder))
        self.warnings.clear()
        self.open()

    def replace_files(self) -> None:
        self.replace(paths, "CONFIG_FILE", self.folder / "config.toml")
        self.replace(paths, "CONFIG_DIR", self.folder)
        self.replace(paths, "ROUTINES_FILE", self.folder / "routines.json")
        self.replace(paths, "HISTORY_FILE", self.folder / "history.jsonl")
        self.replace(paths, "VOICES_DIR", self.voices)

    def replace_computer(self) -> None:
        self.replace(client, "send", self.answer)
        self.replace(downloads, "voice", self.fetch_voice)
        self.replace(recorder, "microphones", lambda: [("mic.usb", "USB microphone")])
        self.replace(t3, "providers", list)
        self.replace(solaar, "installed", lambda: self.solaar_installed)
        self.replace(solaar, "button", lambda: self.solaar_button)
        self.replace(solaar, "buttons", lambda: [("MX Vertical", "DPI Switch")])
        self.replace(solaar, "connect", self.connect_button)
        self.replace(solaar, "disconnect", lambda: self.connect_button("", ""))
        self.replace(doctor, "run", lambda *_: [doctor.Check("core", i18n.tr("System packages"), "ok")])

    def answer(self, message: dict[str, Any], timeout: float = 2) -> dict[str, Any] | None:
        self.sent.append(message)
        return self.reply

    def fetch_voice(self, name: str) -> Path:
        self.fetched.append(name)
        file = self.voices / f"{name}.onnx"
        file.touch()
        return file

    def connect_button(self, _device: str, button: str) -> None:
        self.solaar_button = button

    def open(self) -> None:
        self.threads_before = set(threading.enumerate())
        self.engine, self.backend = window.open_window("start")
        self.addCleanup(self.close)
        self.assertTrue(self.engine.rootObjects(), self.warnings)
        self.window = sip.cast(self.engine.rootObjects()[0], QQuickWindow)
        self.backend.diagnostics.check()
        self.settle()

    def close(self) -> None:
        self.backend.service.polling.stop()
        self.backend.settings.file_check.stop()
        self.backend.settings.set("ui_language", "en")
        self.window.close()
        sip.delete(self.engine)

    def wait(self, milliseconds: int, until: Callable[[], object] = lambda: False) -> None:
        timer = QElapsedTimer()
        timer.start()
        while timer.elapsed() < milliseconds and not until():
            self.application.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 20)
            time.sleep(0.005)

    def wait_for_jobs(self) -> None:
        self.wait(3000, lambda: not self.backend.jobs.busy)
        self.settle()

    def settle(self) -> None:
        last_look: object = None
        times_seen = 0

        def is_settled() -> bool:
            nonlocal last_look, times_seen
            look = None if self.is_working() else self.look()
            times_seen = times_seen + 1 if look and look == last_look else 1
            last_look = look
            return times_seen == LOOKS_THE_SAME_WHEN_SETTLED

        self.wait(3000, is_settled)
        self.assertEqual(times_seen, LOOKS_THE_SAME_WHEN_SETTLED, "the window keeps changing")

    def is_working(self) -> bool:
        return any(thread.daemon for thread in set(threading.enumerate()) - self.threads_before)

    def look(self) -> list[tuple[object, ...]]:
        return [
            (
                item.metaObject().className(),
                item.property("text"),
                item.x(),
                item.y(),
                item.width(),
                item.height(),
            )
            for item in self.items()
        ]

    def show_page(self, name: str) -> None:
        self.window.setProperty("page", name)
        self.settle()

    def items(self) -> list[QQuickItem]:
        return list(_visible_below(self.window.contentItem()))

    def items_of(self, component: str) -> list[QQuickItem]:
        return [
            item for item in self.items() if item.metaObject().className().startswith(f"{component}_QMLTYPE")
        ]

    def texts(self) -> set[str]:
        texts = (item.property("text") for item in self.items())
        return {text for text in texts if isinstance(text, str) and text}

    def press(self, key: Qt.Key, modifier: Qt.KeyboardModifier = NO_MODIFIER) -> None:
        QTest.keyClick(self.window, key, modifier)


def _visible_below(item: QQuickItem) -> Iterator[QQuickItem]:
    yield item
    for child in item.childItems():
        if child.isVisible():
            yield from _visible_below(child)
