from concurrent.futures import ThreadPoolExecutor

from PyQt6.QtCore import QObject, Qt, pyqtSlot
from PyQt6.QtGui import QKeySequence

from skylark import client
from skylark.settings.jobs import Jobs
from skylark.settings.texts import tr

KEYS_THAT_ONLY_MODIFY = {
    Qt.Key.Key_Control,
    Qt.Key.Key_Shift,
    Qt.Key.Key_Alt,
    Qt.Key.Key_Meta,
    Qt.Key.Key_AltGr,
    Qt.Key.Key_Super_L,
    Qt.Key.Key_Super_R,
    Qt.Key.Key_unknown,
    0,
}
FIRST_KEY_WITHOUT_A_CHARACTER = 0x01000000


class ShortcutRecorder(QObject):
    def __init__(self, jobs: Jobs) -> None:
        super().__init__()
        self._jobs = jobs
        self._recording = False
        self._one_message_after_another = ThreadPoolExecutor(1)

    @pyqtSlot(bool)
    def record(self, on: bool) -> None:
        if on == self._recording:
            return
        self._recording = on
        self._one_message_after_another.submit(client.send, {"cmd": "record_keys", "on": on}, timeout=1)

    @pyqtSlot(int, int, result=str)
    def nameOf(self, key: int, modifiers: int) -> str:
        if key in KEYS_THAT_ONLY_MODIFY:
            return ""
        only_shift = not modifiers & ~Qt.KeyboardModifier.ShiftModifier.value
        if only_shift and key < FIRST_KEY_WITHOUT_A_CHARACTER:
            self._jobs.complain(
                tr("You could no longer type that character. Add Ctrl, Alt or Meta (the Windows key).")
            )
            return ""
        without_keypad = modifiers & ~Qt.KeyboardModifier.KeypadModifier.value
        return QKeySequence(without_keypad | key).toString(QKeySequence.SequenceFormat.PortableText)
