import time
from collections.abc import Callable

from skylark.daemon.background import in_thread
from skylark.daemon.dictation import Dictation
from skylark.daemon.feedback import Feedback
from skylark.daemon.messages import Message, text
from skylark.daemon.requests import QtThreadCommand
from skylark.daemon.session import Mode, Session
from skylark.daemon.settings_changes import SettingsChanges
from skylark.daemon.spoken_commands import SpokenCommands
from skylark.daemon.stopping import Stopper
from skylark.i18n import tr
from skylark.input.shortcuts import Shortcuts
from skylark.speech.backend import Backend


def remote_control(
    dictation: Dictation,
    spoken_commands: SpokenCommands,
    stopper: Stopper,
    backend: Backend,
    feedback: Feedback,
    shortcuts: Shortcuts,
    settings_changes: SettingsChanges,
    retype: Callable[[], None],
    quit_daemon: Callable[[], None],
) -> dict[str, QtThreadCommand]:
    def ask(message: Message) -> None:
        if said := text(message, "text").strip():
            mode = Mode.CONTINUE if message.get("continue") else Mode.NEW
            spoken_commands.take(Session(mode, texts=[said]))

    return {
        "press": lambda message: dictation.press(_moment(message)),
        "release": lambda message: dictation.release(_moment(message)),
        "toggle": lambda _message: dictation.toggle(),
        "cancel": lambda _message: dictation.cancel(),
        "pause": lambda _message: dictation.toggle_pause(),
        "ask": ask,
        "stop": lambda _message: in_thread(stopper.stop_everything, name="stop"),
        "load": lambda message: in_thread(backend.load_now, message.get("where", "gpu")),
        "unload": lambda _message: backend.unload_all(tr("unloaded by hand")),
        "reload": lambda _message: settings_changes.reload(),
        "voice_sample": lambda _message: feedback.voice.play_sample(),
        "sound_sample": lambda _message: feedback.chimes.play_sample(),
        "record_keys": lambda message: shortcuts.block(bool(message.get("on"))),
        "retype": lambda _message: retype(),
        "quit": lambda _message: quit_daemon(),
    }


def _moment(message: Message) -> float:
    return float(message.get("t") or time.time())
