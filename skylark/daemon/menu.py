import shutil
from collections.abc import Callable
from dataclasses import dataclass
from functools import partial
from typing import Any

from PyQt6.QtGui import QAction, QGuiApplication, QIcon
from PyQt6.QtWidgets import QMenu

from skylark import paths
from skylark.assistant.turns import Turns
from skylark.config import Config
from skylark.daemon.background import in_thread, launch
from skylark.daemon.dictation import Dictation
from skylark.daemon.history import History
from skylark.daemon.overview import Overview
from skylark.daemon.transcription import Stage, Transcriber
from skylark.daemon.voice import Voice
from skylark.i18n import tr
from skylark.speech.backend import Backend

SHOWN_DICTATIONS = 10
LONGEST_LABEL = 70


@dataclass(frozen=True)
class MenuActions:
    stop_typing: Callable[[], None]
    stop_everything: Callable[[], bool]
    retype: Callable[[], None]
    change_setting: Callable[[str, Any], None]
    quit: Callable[[], None]


class Menu(QMenu):
    def __init__(
        self,
        settings: Config,
        overview: Overview,
        dictation: Dictation,
        transcriber: Transcriber,
        backend: Backend,
        voice: Voice,
        turns: Turns,
        history: History,
        actions: MenuActions,
    ) -> None:
        super().__init__()
        self._settings = settings
        self._overview = overview
        self._dictation = dictation
        self._transcriber = transcriber
        self._backend = backend
        self._voice = voice
        self._turns = turns
        self._history = history
        self._actions = actions
        self.aboutToShow.connect(self.rebuild)
        self.rebuild()

    def rebuild(self) -> None:
        self.clear()
        self._add_state()
        self.addSeparator()
        self._add_dictation()
        self._add_history()
        self.addSeparator()
        self._add_voice_and_model()
        self._add_switches()
        self.addSeparator()
        self.addAction(QIcon.fromTheme("configure"), tr("Settings…"), _open_settings)
        self.addAction(QIcon.fromTheme("application-exit"), tr("Quit"), self._actions.quit)

    def _add_state(self) -> None:
        for line in filter(None, (self._overview.headline(), self._overview.note())):
            self.addAction(line).setEnabled(False)

    def _add_dictation(self) -> None:
        if self._dictation.recording:
            self.addAction(tr("Finish recording"), self._dictation.toggle)
            self.addAction(tr("Cancel recording"), self._dictation.cancel)
        else:
            self.addAction(tr("Start dictating"), self._dictation.toggle)
        if self._transcriber.stage is Stage.TYPING:
            self.addAction(tr("Stop typing"), self._actions.stop_typing)
        if turn := self._turns.running():
            label = tr("Stop the assistant: {text}", text=turn.said[:40])
            self.addAction(label, lambda: in_thread(self._actions.stop_everything))

    def _add_history(self) -> None:
        recent = self.addMenu(tr("Recent dictations"))
        entries = self._history.entries[-SHOWN_DICTATIONS:]
        if not entries:
            recent.addAction(tr("(empty)")).setEnabled(False)
            return
        for entry in reversed(entries):
            text = entry.get("text", "")
            action = recent.addAction(f"{_hour(entry)}  {_shortened(text)}", partial(_copy, text))
            action.setToolTip(text)
        recent.addSeparator()
        recent.addAction(tr("A click copies to the clipboard")).setEnabled(False)
        self.addAction(tr("Type the last one again"), self._actions.retype)

    def _add_voice_and_model(self) -> None:
        if self._voice.speaking:
            self.addAction(tr("Stop speaking"), self._voice.stop)
        elif self._voice.last_text:
            self.addAction(tr("Repeat the last reply"), self._voice.repeat)
        status = self._backend.status()
        if {status.gpu, status.cpu} != {"off"}:
            self.addAction(
                tr("Free the memory (model)"), lambda: self._backend.unload_all(tr("unloaded by hand"))
            )

    def _add_switches(self) -> None:
        change = self._actions.change_setting
        speaks, sees = self._settings.tts_enabled, self._settings.screen_share
        self._add_switch(tr("The assistant speaks"), speaks, partial(change, "tts_enabled"))
        self._add_switch(tr("The assistant sees the screen"), sees, partial(change, "screen_share"))
        self._add_switch(tr("Pause"), self._dictation.paused, self._dictation.set_paused)

    def _add_switch(self, label: str, on: bool, change: Callable[[bool], None]) -> None:
        action = QAction(label, self, checkable=True, checked=on)
        action.triggered.connect(change)
        self.addAction(action)


def _hour(entry: dict[str, Any]) -> str:
    return entry.get("t", "")[len("2026-01-31T") : len("2026-01-31T18:30")]


def _shortened(text: str) -> str:
    return text if len(text) <= LONGEST_LABEL else text[: LONGEST_LABEL - 3] + "…"


def _copy(text: str) -> None:
    if shutil.which("wl-copy"):
        launch("wl-copy", "--", text)
    else:
        QGuiApplication.clipboard().setText(text)


def _open_settings() -> None:
    command = [str(paths.LAUNCHER), "settings"]
    outliving_this_service = ["systemd-run", "--user", "--collect", "--quiet", "--"]
    if shutil.which("systemd-run"):
        command = [*outliving_this_service, *command]
    launch(*command, new_session=True)
