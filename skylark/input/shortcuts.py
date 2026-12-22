"""Global keyboard shortcuts through KDE (KGlobalAccel): hold the keys and speak, let go to finish.

They need no Logitech mouse, no Solaar and no access to the keyboard devices: KWin itself reports the
press and the release. Any mouse button works too once KDE maps it to a key (System Settings → Mouse).
config.toml is the source; the same shortcuts show up in System Settings → Shortcuts.
"""

from __future__ import annotations

import logging

from PyQt6.QtCore import QMetaType, QObject, Qt, QTimer, pyqtSignal, pyqtSlot
from PyQt6.QtDBus import QDBusArgument, QDBusConnection, QDBusMessage
from PyQt6.QtGui import QKeySequence

from skylark.brand import NAME
from skylark.i18n import tr

log = logging.getLogger("skylark.shortcuts")

COMPONENT = "skylark"
ACTIONS = {"dictate": "Dictate", "new": "New command for the assistant", "continue": "Continue with the assistant"}
_DEST, _PATH, _IFACE = "org.kde.kglobalaccel", "/kglobalaccel", "org.kde.KGlobalAccel"
_SET_PRESENT, _NO_AUTOLOADING = 2, 4


def key_code(text: str) -> int:
    """"Meta+Alt+Space" as Qt's number; 0 = none or not a shortcut."""
    seq = QKeySequence(text.strip())
    return seq[0].toCombined() if seq.count() == 1 and seq[0].key() not in (Qt.Key.Key_unknown, 0) else 0


class Shortcuts(QObject):
    pressed = pyqtSignal(str)  # an ACTIONS key
    released = pyqtSignal(str)

    def __init__(self) -> None:
        super().__init__()
        self.errors: dict[str, str] = {}
        self._active: dict[str, int] = {}
        self._unblock = QTimer(self, singleShot=True, interval=10_000)
        self._unblock.timeout.connect(lambda: self.block(False))
        bus, path = QDBusConnection.sessionBus(), f"/component/{COMPONENT}"
        for signal, slot in (("globalShortcutPressed", self._on_pressed), ("globalShortcutReleased", self._on_released)):
            bus.connect(_DEST, path, "org.kde.kglobalaccel.Component", signal, slot)

    @pyqtSlot(QDBusMessage)
    def _on_pressed(self, msg: QDBusMessage) -> None:
        if (action := str(msg.arguments()[1])) in self._active:
            self.pressed.emit(action)

    @pyqtSlot(QDBusMessage)
    def _on_released(self, msg: QDBusMessage) -> None:
        if (action := str(msg.arguments()[1])) in self._active:
            self.released.emit(action)

    @staticmethod
    def _call(method: str, *args) -> QDBusMessage:
        msg = QDBusMessage.createMethodCall(_DEST, _PATH, _IFACE, method)
        msg.setArguments(list(args))
        return QDBusConnection.sessionBus().call(msg, timeout=2000)

    def block(self, on: bool) -> None:
        """Pause every global shortcut in KDE while the settings window records a new one, which may be
        taken. WHY here and with a limit: a window killed meanwhile would leave the desktop without any."""
        self._call("blockGlobalShortcuts", on)
        self._unblock.start() if on else self._unblock.stop()

    def close(self) -> None:
        if self._unblock.isActive():
            self.block(False)

    @staticmethod
    def _ident(action: str) -> QDBusArgument:
        # WHY: PyQt would send a plain list as "av"; KDE knows only "as".
        ident = QDBusArgument()
        ident.add([COMPONENT, action, NAME, tr(ACTIONS[action])], QMetaType.Type.QStringList.value)
        return ident

    def apply(self, wanted: dict[str, str]) -> dict[str, str]:
        """Register the shortcuts ({action: "Meta+Alt+Space"}, "" = none); what went wrong, by action."""
        self.errors = {}
        codes = {action: key_code(text) for action, text in wanted.items()}
        # Let go of what changes, and of what an earlier run left: own keys count as taken too.
        for action, code in codes.items():
            if self._active.get(action) != code or not code:
                self._active.pop(action, None)
                self._call("setInactive", self._ident(action))
                self._call("unRegister", self._ident(action))
        for action, code in codes.items():
            text = wanted[action]
            if action in self._active or not text.strip():
                continue
            first = next(a for a in wanted if codes[a] == code)
            if not code:
                self.errors[action] = tr("“{text}” is not a shortcut", text=text)
            elif first != action:
                self.errors[action] = tr("{text} already means “{action}”", text=text, action=tr(ACTIONS[first]))
            elif self._call("isGlobalShortcutAvailable", code, COMPONENT).arguments() == [False]:
                # WHY ask: KDE accepts taken keys without a word, and then the other one answers.
                self.errors[action] = tr("{text} is taken by another program or KDE", text=text)
            else:
                self._register(action, code)
        for action, why in self.errors.items():
            log.warning("shortcut %s: %s", action, why)
        return self.errors

    def _register(self, action: str, code: int) -> None:
        self._call("doRegister", self._ident(action))
        keys = QDBusArgument()
        keys.beginArray(QMetaType(QMetaType.Type.Int.value))
        keys.add(code, QMetaType.Type.Int.value)
        keys.endArray()
        flags = QDBusArgument()
        flags.add(_SET_PRESENT | _NO_AUTOLOADING, QMetaType.Type.UInt.value)
        reply = self._call("setShortcut", self._ident(action), keys, flags)
        if reply.type() == QDBusMessage.MessageType.ErrorMessage:
            self.errors[action] = reply.errorMessage() or tr("KDE did not accept the shortcut")
        else:
            self._active[action] = code
