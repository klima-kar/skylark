from dataclasses import asdict

from PyQt6.QtCore import QObject, QTimer, pyqtProperty, pyqtSignal, pyqtSlot

from skylark import i18n
from skylark.settings.jobs import Jobs
from skylark.settings.preferences import Preferences
from skylark.settings.service import Service
from skylark.setup import doctor

FIRST_CHECK_MS = 1500


class Diagnostics(QObject):
    changed = pyqtSignal()

    def __init__(self, jobs: Jobs, settings: Preferences, service: Service) -> None:
        super().__init__()
        self._jobs = jobs
        self._checks: list[doctor.Check] = []
        self._checking = False
        settings.language_changed.connect(self.changed)
        service.restarted.connect(self.check)
        QTimer.singleShot(FIRST_CHECK_MS, self.check)

    @pyqtProperty("QVariantList", notify=changed)
    def checks(self) -> list[dict[str, str]]:
        return [_in_current_language(check) for check in self._checks]

    @pyqtProperty(str, notify=changed)
    def worstProblem(self) -> str:
        states = {check.state for check in self._checks}
        return next((state for state in ("fail", "warn") if state in states), "")

    @pyqtProperty(bool, notify=changed)
    def checking(self) -> bool:
        return self._checking

    @pyqtSlot()
    def check(self) -> None:
        if self._checking:
            return
        self._checking = True
        self.changed.emit()
        self._jobs.start(doctor.run, self._show)

    def _show(self, checks: list[doctor.Check]) -> None:
        self._checks = checks
        self._checking = False
        self.changed.emit()


def _in_current_language(check: doctor.Check) -> dict[str, str]:
    return {name: str(i18n.into(value, i18n.current())) for name, value in asdict(check).items()}
