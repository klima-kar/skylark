import subprocess
import threading
from collections.abc import Callable
from functools import partial
from typing import Any

from PyQt6.QtCore import QObject, pyqtProperty, pyqtSignal, pyqtSlot

EXPECTED_ERRORS = (OSError, ValueError, subprocess.SubprocessError)

Work = Callable[[], Any]
Then = Callable[[Any], None]


def _nothing(_result: Any) -> None:
    pass


class Jobs(QObject):
    changed = pyqtSignal()
    said = pyqtSignal(str, bool)
    _returned = pyqtSignal(object)

    def __init__(self) -> None:
        super().__init__()
        self._busy: dict[str, str] = {}
        self._returned.connect(self._run_in_window_thread)

    @pyqtProperty("QVariantMap", notify=changed)
    def busy(self) -> dict[str, str]:
        return self._busy

    def say(self, text: str) -> None:
        self.said.emit(text, False)

    def complain(self, text: str) -> None:
        self.said.emit(text, True)

    def start(self, work: Work, then: Then = _nothing, failed: Then = _nothing) -> None:
        def run() -> None:
            try:
                outcome = partial(then, work())
            except EXPECTED_ERRORS as error:
                outcome = partial(failed, error)
            self._returned.emit(outcome)

        threading.Thread(target=run, daemon=True).start()

    def start_once(
        self, name: str, progress: str, work: Work, then: Then = _nothing, failed: Then = _nothing
    ) -> None:
        if name in self._busy:
            return
        self.show_progress(name, progress)

        def finishing(callback: Then) -> Then:
            def finish(result: Any) -> None:
                self._finish(name)
                callback(result)

            return finish

        self.start(work, finishing(then), finishing(failed))

    def show_progress(self, name: str, progress: str) -> None:
        self._busy = {**self._busy, name: progress}
        self.changed.emit()

    def _finish(self, name: str) -> None:
        self._busy = {other: progress for other, progress in self._busy.items() if other != name}
        self.changed.emit()

    @pyqtSlot(object)
    def _run_in_window_thread(self, outcome: Callable[[], None]) -> None:
        outcome()
