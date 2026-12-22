from collections.abc import Callable
from contextlib import suppress
from pathlib import Path

from PyQt6.QtCore import QObject, QTimer, pyqtSignal

from skylark.settings.jobs import Jobs
from skylark.settings.texts import tr

PROGRESS_MS = 1000


class Downloads(QObject):
    finished = pyqtSignal()

    def __init__(self, jobs: Jobs) -> None:
        super().__init__()
        self._jobs = jobs

    def start(self, name: str, folder: Path, fetch: Callable[[], Path], then: Callable[[], None]) -> None:
        if name in self._jobs.busy:
            return
        meter = self._meter(name, folder)

        def succeeded(_path: Path) -> None:
            meter.stop()
            then()
            self.finished.emit()

        def failed(error: Exception) -> None:
            meter.stop()
            self._jobs.complain(tr("{name} was not downloaded: {error}", name=name, error=error))
            self.finished.emit()

        meter.start()
        self._jobs.start_once(name, tr("Downloading…"), fetch, succeeded, failed)

    def _meter(self, name: str, folder: Path) -> QTimer:
        size_before = _size(folder)

        def show_progress() -> None:
            with suppress(OSError):
                megabytes = (_size(folder) - size_before) / 1e6
                self._jobs.show_progress(name, f"{megabytes:.0f} MB")

        meter = QTimer(self, interval=PROGRESS_MS)
        meter.timeout.connect(show_progress)
        return meter


def _size(folder: Path) -> int:
    files = (path for path in folder.rglob("*") if path.is_file() and not path.is_symlink())
    return sum(path.stat().st_size for path in files)
