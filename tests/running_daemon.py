import json
import os
import threading
import time
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest import mock

os.environ["QT_QPA_PLATFORM"] = "offscreen"

import numpy as np
from PyQt6.QtCore import QObject, pyqtSignal
from PyQt6.QtWidgets import QApplication

from skylark import client, paths
from skylark.daemon import transcription
from skylark.daemon.equipment import Equipment
from skylark.daemon.service import Daemon
from skylark.daemon.threads import SendError, ThreadIsGone
from skylark.desktop.screens import Monitor
from skylark.speech.backend import Status
from skylark.speech.recorder import RATE
from tests.temporary import InTemporaryFolder

APPLICATION = QApplication.instance() or QApplication([])
READY = Status(gpu="ready", cpu="off", active="gpu", model="large-v3", unload_in=None, note="")
MONITOR = Monitor("main", "DP-1", 0, 0, 1000, 500)


def wait_until(condition: Callable[[], object], seconds: float = 5) -> bool:
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        APPLICATION.processEvents()
        if condition():
            return True
        time.sleep(0.005)
    return False


class FakeTyper:
    def __init__(self) -> None:
        self.typed: list[str] = []
        self.cancelled = 0

    def type(self, text: str, _delay_ms: float) -> bool:
        self.typed.append(text)
        return True

    def cancel(self) -> None:
        self.cancelled += 1

    def close(self) -> None:
        pass


class FakeModifiers:
    def __init__(self) -> None:
        self.keys: set[str] = set()
        self.liftable = True
        self.lifted = 0

    def held(self) -> set[str]:
        return self.keys

    def can_lift(self) -> bool:
        return self.liftable

    def lift(self) -> bool:
        self.lifted += self.liftable
        return self.liftable

    def readable(self) -> bool:
        return True

    def refresh(self) -> None:
        pass


class FakeShortcuts(QObject):
    pressed = pyqtSignal(str)
    released = pyqtSignal(str)

    def __init__(self) -> None:
        super().__init__()
        self.errors: dict[str, str] = {}
        self.applied: list[dict[str, str]] = []

    def apply(self, wanted: dict[str, str]) -> None:
        self.applied.append(wanted)

    def close(self) -> None:
        pass


class FakeMicrophone:
    def __init__(self) -> None:
        self.seconds = 2.0
        self.broken = False
        self.on_phrase: Callable[[np.ndarray, Any], bool] | None = None
        self.on_lull: Callable[[np.ndarray], Any] | None = None
        self.recording: Any = None

    def recorder(self, *_settings: Any, on_phrase: Any, on_lull: Any, **_options: Any) -> Any:
        self.on_phrase, self.on_lull = on_phrase, on_lull
        audio = np.zeros(int(self.seconds * RATE), dtype=np.float32)
        self.recording = SimpleNamespace(
            start=self._start,
            stop=lambda: audio,
            all_audio=lambda: audio,
            duration=self.seconds,
            phrases=0,
            draft=None,
            error=None,
        )
        return self.recording

    def _start(self) -> None:
        if self.broken:
            raise OSError("no microphone")


class FakeSounds:
    def __init__(self) -> None:
        self.played: list[str] = []
        self.volumes: list[float] = []

    def tuned(self, _folder: Path, volume: float) -> "FakeSounds":
        self.volumes.append(volume)
        return self

    def play(self, name: str) -> None:
        self.played.append(name)


class FakeSpeaker:
    def __init__(self) -> None:
        self.said: list[str] = []
        self.speaking = False
        self.last_text = ""
        self.stopped = 0

    def say(self, text: str, *_how: Any) -> None:
        self.said.append(text)
        self.last_text = text

    def stop(self) -> None:
        self.stopped += 1

    def use(self, *_voice: Any) -> None:
        pass

    def warm(self) -> None:
        pass

    def close(self) -> None:
        pass


class FakeBackend:
    def __init__(self) -> None:
        self.hears = ""
        self.crash: Exception | None = None
        self.for_assistant: list[bool] = []
        self.unloaded: list[str] = []
        self.kept_ready = 0
        self.shown = READY

    def transcribe(self, clip: str, context: str = "", assistant: bool = False) -> dict[str, Any]:
        assert Path(clip).exists()
        if self.crash:
            raise self.crash
        self.for_assistant.append(assistant)
        return {"text": self.hears, "backend": "gpu", "model": "large-v3", "ms": 100, "context": context}

    def status(self) -> Status:
        return self.shown

    def unload_all(self, reason: str) -> None:
        self.unloaded.append(reason)

    def prepare(self) -> None:
        pass

    def keep_ready(self) -> None:
        self.kept_ready += 1

    def shutdown(self) -> None:
        pass


class FakeOverlay:
    def __init__(self) -> None:
        self.shown: list[str] = []

    def show(self, items: list[dict[str, Any]], **_how: Any) -> dict[str, Any]:
        self.shown += [item["text"] for item in items]
        return {"ok": True}

    def clear(self, _tag: str = "") -> dict[str, Any]:
        return {"ok": True}


class FakeDesk:
    def __init__(self) -> None:
        self.monitors = {"main": MONITOR}
        self.windows = SimpleNamespace(list=list, active=lambda: None)
        self.pill = FakeOverlay()
        self.is_locked = False
        self.confirm_pending = False
        self.answers: list[str] = []
        self.opened: list[str] = []
        self.screens_read = 0
        self.refused = 0

    def overlay(self) -> FakeOverlay:
        return self.pill

    def screen_under_the_mouse(self) -> str:
        return MONITOR.name

    def locked(self) -> bool:
        return self.is_locked

    def answer(self, text: str, free: bool = False) -> bool:
        if self.confirm_pending:
            self.answers.append(text)
        return self.confirm_pending

    def refuse(self) -> None:
        self.refused += 1

    def read_screens(self) -> None:
        self.screens_read += 1

    def screenshot(
        self, which: str = "cursor", captured: Callable[[], None] = lambda: None
    ) -> dict[str, Any]:
        captured()
        shot = {"monitor": "main", "path": f"/shots/{which}.png", "width": 1000, "height": 500}
        return {"ok": True, "shots": [shot], "cursor": {"monitor": "main", "x": 5, "y": 7}}

    def open_url(self, url: str, _browser: str | None = None) -> dict[str, Any]:
        self.opened.append(url)
        return {"ok": True}

    def close(self) -> None:
        pass


class FakeThreads:
    def __init__(self) -> None:
        self.started: list[str] = []
        self.continued: list[tuple[str, str]] = []
        self.reply = "All done."
        self.error: SendError | None = None
        self.expected: list[str] = []
        self.gone = False
        self.answering = threading.Event()
        self.answering.set()

    def ensure_installed(self) -> None:
        pass

    def expect(self, mode: str) -> None:
        self.expected.append(mode)

    def close(self) -> None:
        pass

    def last(self) -> str | None:
        return f"thread-{len(self.started)}" if self.started else None

    def start(self, text: str) -> str:
        self.started.append(text)
        return self._answer()

    def continue_with(self, thread: str, text: str) -> str:
        if self.gone:
            raise ThreadIsGone("gone", detail="gone")
        self.continued.append((thread, text))
        return self._answer()

    def show(self, _thread: str) -> dict[str, Any]:
        return {"thread": {"status": "running"}}

    def _answer(self) -> str:
        self.answering.wait(5)
        if self.error:
            raise self.error
        return self.reply


class RunningDaemon(InTemporaryFolder):
    button_keys = 'dictate_key = "none"\nassistant_new_key = "ctrl"\nassistant_continue_key = "shift"\n'

    def setUp(self) -> None:
        super().setUp()
        self._move_files_to_the_temporary_folder()
        self.write_settings("keep_clips = 3\n")
        self.typer, self.modifiers, self.shortcuts = FakeTyper(), FakeModifiers(), FakeShortcuts()
        self.microphone, self.sounds, self.speaker = FakeMicrophone(), FakeSounds(), FakeSpeaker()
        self.backend, self.desk, self.threads = FakeBackend(), FakeDesk(), FakeThreads()
        self.application = mock.Mock()
        self.daemon = Daemon(self.application, self._equipment())
        self.daemon.start()
        self.addCleanup(self.daemon.quit)

    def write_settings(self, text: str) -> None:
        english = 'ui_language = "en"\nassistant_confirm_seconds = 0\n'
        paths.CONFIG_FILE.write_text(english + self.button_keys + text)

    def ask(self, **message: Any) -> dict[str, Any]:
        replies: list[dict[str, Any]] = []
        thread = threading.Thread(target=lambda: replies.append(client.request(message, timeout=5)))
        thread.start()
        self.assertTrue(wait_until(lambda: not thread.is_alive()))
        return replies[0]

    def speak(self, text: str, **message: Any) -> None:
        self.backend.hears = text
        self.ask(cmd="press", **message)
        self.assertTrue(wait_until(lambda: self.ask(cmd="status")["recording"]))
        self.ask(cmd="release")

    def history(self) -> list[dict[str, Any]]:
        if not paths.HISTORY_FILE.exists():
            return []
        return [json.loads(line) for line in paths.HISTORY_FILE.read_text().splitlines()]

    def assertSoon(self, condition: Callable[[], object]) -> None:
        self.assertTrue(wait_until(condition))

    def _equipment(self) -> Equipment:
        return Equipment(
            typer=lambda: self.typer,
            modifiers=self.modifiers,
            escape_key=lambda _something_to_stop, _stop: None,
            shortcuts=lambda: self.shortcuts,
            recorder=self.microphone.recorder,
            sounds=self.sounds.tuned,
            speaker=lambda _python, _voice: self.speaker,
            backend=lambda *_arguments: self.backend,
            desk=lambda *_arguments, **_options: self.desk,
            controls=lambda: SimpleNamespace(warm=lambda: None, close=lambda: None),
            threads=lambda _settings: self.threads,
        )

    def _move_files_to_the_temporary_folder(self) -> None:
        files = {
            "CONFIG_FILE": "config.toml",
            "ROUTINES_FILE": "routines.json",
            "STATE_DIR": "state",
            "HISTORY_FILE": "state/history.jsonl",
            "CLIPS_DIR": "state/clips",
            "RUNTIME_DIR": "run",
            "SOCKET": "run/skylark.sock",
        }
        for name, place in files.items():
            self.replace(paths, name, self.folder / place)
        self.replace(transcription, "IO_DIR", self.folder / "io")
        transcription.IO_DIR.mkdir()
