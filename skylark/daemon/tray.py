import time
from collections.abc import Callable
from typing import Any

from PyQt6.QtCore import QObject, QTimer
from PyQt6.QtGui import QColor, QGuiApplication, QIcon, QPalette
from PyQt6.QtWidgets import QSystemTrayIcon

from skylark import icons
from skylark.brand import NAME
from skylark.daemon.dictation import Dictation
from skylark.daemon.menu import Menu, open_settings
from skylark.daemon.overview import Overview
from skylark.daemon.session import Mode
from skylark.daemon.transcription import Transcriber
from skylark.i18n import tr
from skylark.speech.backend import Backend

FRAME_MS = 50
FRAMES_IN_A_CYCLE = 20
REFRESH_MS = 15_000
MESSAGE_MS = 5000
ERROR_SECONDS = 6
RECORDING_COLORS = {Mode.DICTATE: icons.RED, Mode.NEW: icons.TEAL, Mode.CONTINUE: icons.SKY}


class Tray(QObject):
    def __init__(
        self, overview: Overview, dictation: Dictation, transcriber: Transcriber, backend: Backend, menu: Menu
    ) -> None:
        super().__init__()
        self._overview = overview
        self._dictation = dictation
        self._transcriber = transcriber
        self._backend = backend
        self._error_until = 0.0
        self._frame = 0
        self._shown: tuple[Callable[..., QIcon], tuple[Any, ...]] | None = None
        self._icon = QSystemTrayIcon()
        self._icon.activated.connect(self._on_activated)
        self._icon.setContextMenu(menu)
        self._animation = QTimer(self, interval=FRAME_MS)
        self._animation.timeout.connect(self._animate)
        self._refresher = QTimer(self, interval=REFRESH_MS)
        self._refresher.timeout.connect(self.refresh)

    def show(self) -> None:
        self.refresh()
        self._refresher.start()
        self._icon.show()

    def hide(self) -> None:
        self._icon.hide()

    def refresh(self) -> None:
        if self._something_moves() and not self._animation.isActive():
            self._animation.start()
        self._draw()
        if (tooltip := self._overview.tooltip()) != self._icon.toolTip():
            self._icon.setToolTip(tooltip)

    def show_message(self, title: str, text: str) -> None:
        self._icon.showMessage(title, text, QSystemTrayIcon.MessageIcon.Information, MESSAGE_MS)

    def show_error(self, message: str) -> None:
        self._error_until = time.monotonic() + ERROR_SECONDS
        self.show_message(f"{NAME}: {tr('error')}", message)
        self.refresh()

    def _on_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason == QSystemTrayIcon.ActivationReason.Trigger:
            open_settings()
        elif reason == QSystemTrayIcon.ActivationReason.MiddleClick:
            self._dictation.toggle_pause()

    def _animate(self) -> None:
        self._frame = (self._frame + 1) % FRAMES_IN_A_CYCLE
        if not self._something_moves():
            self._animation.stop()
        self._draw()

    def _something_moves(self) -> bool:
        status = self._backend.status()
        return (
            self._dictation.recording
            or self._transcriber.busy
            or "loading" in (status.gpu, status.cpu)
            or self._shows_error()
        )

    def _shows_error(self) -> bool:
        return time.monotonic() < self._error_until

    def _draw(self) -> None:
        picture = self._picture()
        if picture != self._shown:
            self._shown = picture
            draw, arguments = picture
            self._icon.setIcon(draw(*arguments))

    def _picture(self) -> tuple[Callable[..., QIcon], tuple[Any, ...]]:
        phase = self._frame / FRAMES_IN_A_CYCLE
        if recording := self._dictation.current:
            return icons.recording, (self._dictation.level, phase, RECORDING_COLORS[recording.session.mode])
        if self._transcriber.busy:
            return icons.working, (phase,)
        if self._shows_error():
            return icons.error, (_panel_text_color(),)
        if self._dictation.paused:
            return icons.paused, ()
        status = self._backend.status()
        loading = status.active is None and "loading" in (status.gpu, status.cpu)
        return icons.idle, (_panel_text_color(), status.active, loading, phase if loading else 0.0)


def _panel_text_color() -> QColor:
    return QGuiApplication.palette().color(QPalette.ColorRole.WindowText)
