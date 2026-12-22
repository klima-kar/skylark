from typing import Any

from PyQt6.QtCore import QObject, pyqtProperty, pyqtSignal, pyqtSlot
from PyQt6.QtGui import QGuiApplication, QScreen

from skylark.settings.jobs import Jobs
from skylark.settings.preferences import Preferences
from skylark.settings.texts import tr


class Monitors(QObject):
    changed = pyqtSignal()

    def __init__(self, jobs: Jobs, settings: Preferences) -> None:
        super().__init__()
        self._jobs = jobs
        self._settings = settings
        application = QGuiApplication.instance()
        application.screenAdded.connect(self.changed)
        application.screenRemoved.connect(self.changed)

    @pyqtProperty("QVariantList", notify=changed)
    def all(self) -> list[dict[str, Any]]:
        return [_described(screen) for screen in QGuiApplication.screens()]

    @pyqtSlot(str, bool)
    def show(self, name: str, shown: bool) -> None:
        names = [screen.name() for screen in QGuiApplication.screens()]
        shown_before = self._settings.config.desk_screens or names
        shown_now = [other for other in names if (shown if other == name else other in shown_before)]
        if not shown_now:
            self._jobs.complain(
                tr(
                    "Leave at least one monitor. "
                    "To let the assistant see nothing, switch off “Seeing the screen”."
                )
            )
            self._settings.announce()
            return
        self._settings.set("desk_screens", [] if shown_now == names else shown_now)


def _described(screen: QScreen) -> dict[str, Any]:
    area, ratio = screen.geometry(), screen.devicePixelRatio()
    return {
        "id": screen.name(),
        "label": f"{screen.manufacturer()} {screen.model()}".strip() or screen.name(),
        "resolution": f"{round(area.width() * ratio)} × {round(area.height() * ratio)}",
        "x": area.x(),
        "y": area.y(),
        "width": area.width(),
        "height": area.height(),
    }
