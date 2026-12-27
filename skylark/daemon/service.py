import logging
import signal
import sys
from logging.handlers import RotatingFileHandler

from PyQt6.QtCore import QTimer
from PyQt6.QtWidgets import QApplication

from skylark import config, paths
from skylark.background import in_thread
from skylark.brand import NAME
from skylark.daemon.adaptations import adaptations, apply_shortcuts, warm_controls
from skylark.daemon.assistant import Assistant
from skylark.daemon.chimes import Chimes
from skylark.daemon.dictation import Dictation
from skylark.daemon.equipment import Equipment
from skylark.daemon.events import Events
from skylark.daemon.feedback import Feedback
from skylark.daemon.history import History
from skylark.daemon.listening import Listening
from skylark.daemon.menu import Menu, MenuActions
from skylark.daemon.overview import Overview
from skylark.daemon.remote_control import remote_control
from skylark.daemon.requests import Requests
from skylark.daemon.server import Server
from skylark.daemon.session import Session
from skylark.daemon.settings_changes import SettingsChanges
from skylark.daemon.text_output import TextOutput
from skylark.daemon.transcription import Transcriber
from skylark.daemon.tray import Tray
from skylark.daemon.voice import Voice
from skylark.desktop.hud import Hud
from skylark.desktop.overlay import start_overlay
from skylark.i18n import tr

KEYBOARD_SCAN_MS = 120_000
FOCUS_RETURNS_FROM_THE_MENU_MS = 400
CHECK_FOR_SIGNALS_MS = 300

log = logging.getLogger("skylark")


class Daemon:
    def __init__(self, app: QApplication, equipment: Equipment | None = None) -> None:
        self._app = app
        self._equipment = equipment or Equipment()
        self._settings, self._settings_problem = config.load()
        self._history = History()
        self._create_desktop()
        self._create_dictation()
        self._threads = self._equipment.threads(self._settings)
        self._assistant = Assistant(
            self._settings,
            self._feedback,
            self._threads,
            self._desk,
            self._controls,
            self._typer,
            self._output,
            self._dictation,
        )
        self._create_tray()
        self._create_server()

    def start(self) -> None:
        self._transcriber.finished.connect(self._on_finished)
        self._dictation.command_began.connect(self._threads.expect)
        self._events.changed.connect(self._tray.refresh)
        self._events.notice.connect(self._tray.show_message)
        self._events.failed.connect(self._show_failure)
        self._shortcuts.pressed.connect(self._dictation.shortcut_pressed)
        self._shortcuts.released.connect(self._dictation.shortcut_released)
        stopper = self._assistant.stopper
        self._equipment.escape_key(stopper.something_to_stop, stopper.stop_everything)
        warm_controls(self._settings, self._controls)
        self._keep_scanning_keyboards()
        self._tray.show()
        apply_shortcuts(self._settings, self._shortcuts)
        self._server.start()
        self._backend.keep_ready()
        if self._settings_problem:
            self._tray.show_message(f"{NAME}: {tr('settings')}", self._settings_problem.text)

    def quit(self) -> None:
        log.info("quitting")
        self._tray.hide()
        self._shortcuts.close()
        self._backend.shutdown()
        self._threads.close()
        self._typer.close()
        self._feedback.voice.close()
        self._assistant.reminders.close()
        self._controls.close()
        self._desk.close()
        self._server.close()
        self._app.quit()

    def _create_desktop(self) -> None:
        equipment, settings = self._equipment, self._settings
        self._events = events = Events()
        voice = Voice(settings, equipment.speaker, events.changed.emit)
        self._typer = equipment.typer()
        self._output = TextOutput(settings, self._typer, equipment.modifiers)
        self._controls = equipment.controls()
        self._shortcuts = equipment.shortcuts()
        self._desk = desk = equipment.desk(settings, say=voice.say, overlay_factory=start_overlay)
        hud = Hud(desk.overlay, desk.screen_under_the_mouse, lambda: settings.hud and not desk.locked())
        self._feedback = Feedback(hud, voice, Chimes(settings, equipment.sounds), events)

    def _create_dictation(self) -> None:
        equipment, settings, events = self._equipment, self._settings, self._events
        self._backend = equipment.backend(settings, events.changed.emit, events.notice.emit)
        self._transcriber = Transcriber(
            self._backend, self._output, self._desk, self._feedback, self._take_command
        )
        self._dictation = Dictation(
            settings,
            equipment.recorder,
            equipment.modifiers,
            self._backend,
            self._transcriber,
            self._output,
            Listening(settings, self._desk, self._feedback.hud),
            self._feedback,
            self._desk.locked,
        )

    def _create_tray(self) -> None:
        dictation, transcriber, backend = self._dictation, self._transcriber, self._backend
        turns, hud, voice = self._assistant.turns, self._feedback.hud, self._feedback.voice
        self._settings_changes = SettingsChanges(
            self._settings,
            adaptations(
                self._settings,
                self._feedback.chimes,
                self._desk,
                voice,
                self._controls,
                self._shortcuts,
                backend,
            ),
            self._events,
        )
        self._overview = Overview(
            dictation, transcriber, backend, voice, turns, hud, self._history, self._shortcuts
        )
        self.menu = Menu(
            self._settings,
            self._overview,
            dictation,
            transcriber,
            backend,
            voice,
            turns,
            self._history,
            self._menu_actions(),
        )
        self._tray = Tray(self._overview, dictation, transcriber, backend, self.menu)

    def _menu_actions(self) -> MenuActions:
        return MenuActions(
            stop_typing=self._output.cancel,
            stop_everything=self._assistant.stopper.stop_everything,
            retype=self._retype,
            change_setting=self._settings_changes.change,
            quit=self.quit,
        )

    def _create_server(self) -> None:
        controls = remote_control(
            self._dictation,
            self._assistant.spoken_commands,
            self._assistant.stopper,
            self._backend,
            self._feedback,
            self._shortcuts,
            self._settings_changes,
            self._retype,
            self.quit,
        )
        self._requests = Requests(
            self._overview,
            self._transcriber,
            self._assistant.turns,
            self._assistant.desktop_requests,
            controls,
        )
        self._server = Server(self._requests.answer)

    def _take_command(self, session: Session) -> None:
        self._assistant.spoken_commands.take(session)

    def _keep_scanning_keyboards(self) -> None:
        in_thread(self._equipment.modifiers.refresh, name="keys")
        self._keyboard_scans = QTimer(interval=KEYBOARD_SCAN_MS)
        self._keyboard_scans.timeout.connect(lambda: in_thread(self._equipment.modifiers.refresh))
        self._keyboard_scans.start()

    def _on_finished(self, session: Session) -> None:
        self._history.record(session)
        nobody_saw_the_gap = session.types_at_the_end or not session.text
        if session.errors and nobody_saw_the_gap:
            self._show_failure(session.errors[-1])
        elif not session.text:
            self._feedback.chimes.play("cancel")
        self._tray.refresh()

    def _show_failure(self, message: str) -> None:
        log.error("%s", message)
        self._feedback.chimes.play("error")
        self._tray.show_error(message)

    def _retype(self) -> None:
        if self._history.entries:
            text = self._history.entries[-1]["text"]
            QTimer.singleShot(FOCUS_RETURNS_FROM_THE_MENU_MS, lambda: in_thread(self._output.type, text))


def run() -> int:
    _log_to_file_and_journal()
    survive_errors_in_qt_slots()
    app = QApplication(sys.argv)
    app.setApplicationName("skylark")
    app.setDesktopFileName("skylark")
    app.setQuitOnLastWindowClosed(False)
    daemon = Daemon(app)
    daemon.start()
    for name in (signal.SIGTERM, signal.SIGINT):
        signal.signal(name, lambda *_: daemon.quit())
    let_python_see_signals = QTimer(interval=CHECK_FOR_SIGNALS_MS)
    let_python_see_signals.timeout.connect(lambda: None)
    let_python_see_signals.start()
    return app.exec()


def survive_errors_in_qt_slots() -> None:
    sys.excepthook = lambda *error: log.critical("unhandled error", exc_info=error)


def _log_to_file_and_journal() -> None:
    paths.STATE_DIR.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        handlers=[
            RotatingFileHandler(paths.LOG_FILE, maxBytes=1_000_000, backupCount=2),
            logging.StreamHandler(sys.stderr),
        ],
    )
