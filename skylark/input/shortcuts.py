import logging
from typing import Any

from PyQt6.QtCore import QMetaType, QObject, Qt, QTimer, pyqtSignal, pyqtSlot
from PyQt6.QtDBus import QDBusArgument, QDBusConnection, QDBusMessage
from PyQt6.QtGui import QKeySequence

from skylark.brand import NAME
from skylark.i18n import tr

log = logging.getLogger("skylark.shortcuts")

COMPONENT = "skylark"
ACTIONS = {
    "dictate": "Dictate",
    "new": "New command for the assistant",
    "continue": "Continue with the assistant",
}
_SERVICE, _PATH, _INTERFACE = "org.kde.kglobalaccel", "/kglobalaccel", "org.kde.KGlobalAccel"
_COMPONENT_INTERFACE = "org.kde.kglobalaccel.Component"
_SET_PRESENT, _NO_AUTOLOADING = 2, 4
_LONGEST_BLOCK_MS = 10_000
_CALL_TIMEOUT_MS = 2000


class Shortcuts(QObject):
    pressed = pyqtSignal(str)
    released = pyqtSignal(str)

    def __init__(self) -> None:
        super().__init__()
        self.errors: dict[str, str] = {}
        self._active: dict[str, int] = {}
        self._unblock = QTimer(self, singleShot=True, interval=_LONGEST_BLOCK_MS)
        self._unblock.timeout.connect(lambda: self.block(False))
        signals = {"globalShortcutPressed": self._on_pressed, "globalShortcutReleased": self._on_released}
        for signal, slot in signals.items():
            QDBusConnection.sessionBus().connect(
                _SERVICE, f"/component/{COMPONENT}", _COMPONENT_INTERFACE, signal, slot
            )

    def apply(self, wanted: dict[str, str]) -> dict[str, str]:
        self.errors = {}
        codes = {action: key_code(text) for action, text in wanted.items()}
        self._release_changed_and_left_by_earlier_runs(codes)
        for action, text in wanted.items():
            if action in self._active or not text.strip():
                continue
            if problem := _problem(action, text, codes) or _register(action, codes[action]):
                self.errors[action] = problem
                log.warning("shortcut %s: %s", action, problem)
            else:
                self._active[action] = codes[action]
        return self.errors

    def block(self, on: bool) -> None:
        _call("blockGlobalShortcuts", on)
        if on:
            self._unblock.start()
        else:
            self._unblock.stop()

    def close(self) -> None:
        if self._unblock.isActive():
            self.block(False)

    def _release_changed_and_left_by_earlier_runs(self, codes: dict[str, int]) -> None:
        for action, code in codes.items():
            if code and self._active.get(action) == code:
                continue
            self._active.pop(action, None)
            _call("setInactive", _identity(action))
            _call("unRegister", _identity(action))

    @pyqtSlot(QDBusMessage)
    def _on_pressed(self, message: QDBusMessage) -> None:
        if (action := _action(message)) in self._active:
            self.pressed.emit(action)

    @pyqtSlot(QDBusMessage)
    def _on_released(self, message: QDBusMessage) -> None:
        if (action := _action(message)) in self._active:
            self.released.emit(action)


def key_code(text: str) -> int:
    sequence = QKeySequence(text.strip())
    if sequence.count() != 1 or sequence[0].key() in (Qt.Key.Key_unknown, 0):
        return 0
    return sequence[0].toCombined()


def _problem(action: str, text: str, codes: dict[str, int]) -> str:
    code = codes[action]
    if not code:
        return tr("“{text}” is not a shortcut", text=text)
    first = next(other for other in codes if codes[other] == code)
    if first != action:
        return tr("{text} already means “{action}”", text=text, action=tr(ACTIONS[first]))
    if _silently_taken(code):
        return tr("{text} is taken by another program or KDE", text=text)
    return ""


def _silently_taken(code: int) -> bool:
    return _call("isGlobalShortcutAvailable", code, COMPONENT).arguments() == [False]


def _register(action: str, code: int) -> str:
    _call("doRegister", _identity(action))
    reply = _call("setShortcut", _identity(action), _integers(code), _flags(_SET_PRESENT | _NO_AUTOLOADING))
    if reply.type() == QDBusMessage.MessageType.ErrorMessage:
        return reply.errorMessage() or tr("KDE did not accept the shortcut")
    return ""


def _identity(action: str) -> QDBusArgument:
    return _typed([COMPONENT, action, NAME, tr(ACTIONS[action])], QMetaType.Type.QStringList)


def _flags(flags: int) -> QDBusArgument:
    return _typed(flags, QMetaType.Type.UInt)


def _integers(*values: int) -> QDBusArgument:
    array = QDBusArgument()
    array.beginArray(QMetaType(QMetaType.Type.Int.value))
    for value in values:
        array.add(value, QMetaType.Type.Int.value)
    array.endArray()
    return array


def _typed(value: Any, kind: QMetaType.Type) -> QDBusArgument:
    argument = QDBusArgument()
    argument.add(value, kind.value)
    return argument


def _call(method: str, *arguments: Any) -> QDBusMessage:
    message = QDBusMessage.createMethodCall(_SERVICE, _PATH, _INTERFACE, method)
    message.setArguments(list(arguments))
    return QDBusConnection.sessionBus().call(message, timeout=_CALL_TIMEOUT_MS)


def _action(message: QDBusMessage) -> str:
    return str(message.arguments()[1])
