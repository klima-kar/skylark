from collections.abc import Callable
from typing import Any

from PyQt6.QtCore import QObject, pyqtProperty, pyqtSignal, pyqtSlot

from skylark.input import solaar
from skylark.settings.choices import Option, option
from skylark.settings.jobs import Jobs
from skylark.settings.texts import tr


class MouseButton(QObject):
    changed = pyqtSignal()

    def __init__(self, jobs: Jobs) -> None:
        super().__init__()
        self._jobs = jobs
        self._found: list[tuple[str, str]] = []

    @pyqtProperty(bool, notify=changed)
    def usesSolaar(self) -> bool:
        return bool(solaar.button()) or solaar.installed()

    @pyqtProperty(str, notify=changed)
    def connected(self) -> str:
        return solaar.button()

    @pyqtProperty("QVariantList", notify=changed)
    def found(self) -> list[Option]:
        return [option(f"{device}\n{button}", f"{button} · {device}") for device, button in self._found]

    @pyqtSlot()
    def find(self) -> None:
        def show(buttons: list[tuple[str, str]]) -> None:
            self._found = buttons
            if not buttons:
                self._jobs.complain(tr("Solaar sees no mouse with a button to hand over."))

        self._ask_every_device(solaar.buttons, show)

    @pyqtSlot(str)
    def use(self, device_and_button: str) -> None:
        self._ask_every_device(lambda: solaar.connect(*device_and_button.split("\n")))

    @pyqtSlot()
    def giveBack(self) -> None:
        self._ask_every_device(solaar.disconnect)

    def _ask_every_device(self, work: Callable[[], Any], then: Callable[[Any], None] | None = None) -> None:
        def succeeded(result: Any) -> None:
            if then:
                then(result)
            self.changed.emit()

        def failed(error: Exception) -> None:
            self._jobs.complain(tr("Solaar: {error}", error=error))
            self.changed.emit()

        self._jobs.start_once("mouse", tr("One moment…"), work, succeeded, failed)
