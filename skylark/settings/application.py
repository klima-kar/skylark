import subprocess
from pathlib import Path
from typing import Any

from PyQt6.QtCore import QObject, pyqtProperty, pyqtSignal, pyqtSlot
from PyQt6.QtGui import QFontDatabase, QGuiApplication

from skylark import brand, i18n, icons, paths
from skylark.settings.jobs import Jobs
from skylark.settings.preferences import Preferences
from skylark.settings.texts import tr


class Application(QObject):
    language_changed = pyqtSignal()

    def __init__(self, first_page: str, jobs: Jobs, settings: Preferences) -> None:
        super().__init__()
        self._first_page = first_page
        self._jobs = jobs
        self._settings = settings
        settings.language_changed.connect(self.language_changed)

    @pyqtProperty(str, constant=True)
    def name(self) -> str:
        return brand.NAME

    @pyqtProperty(str, constant=True)
    def version(self) -> str:
        return brand.VERSION

    @pyqtProperty(str, notify=language_changed)
    def title(self) -> str:
        return tr("{name}: settings", name=brand.NAME)

    @pyqtProperty(str, notify=language_changed)
    def decimalPoint(self) -> str:
        return i18n.number(0)[1]

    @pyqtProperty(str, constant=True)
    def firstPage(self) -> str:
        return self._first_page

    @pyqtProperty(str, constant=True)
    def fixedWidthFont(self) -> str:
        return QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont).family()

    @pyqtProperty("QVariantList", constant=True)
    def dawn(self) -> list[dict[str, Any]]:
        return [{"position": position, "color": color} for position, color in icons.DAWN]

    @pyqtProperty(str, constant=True)
    def logoTail(self) -> str:
        return icons.TAIL

    @pyqtSlot(float, result=str)
    def logoWing(self, lift: float) -> str:
        return icons.wing(lift)

    @pyqtSlot(str)
    def copy(self, text: str) -> None:
        QGuiApplication.clipboard().setText(text)
        self._jobs.say(tr("Copied."))

    @pyqtSlot(str)
    def open(self, name: str) -> None:
        files = {
            "config": paths.CONFIG_FILE,
            "log": paths.LOG_FILE,
            "clips": paths.CLIPS_DIR,
            "about_me": Path(self._settings.config.assistant_project).expanduser() / "CLAUDE.local.md",
            "readme": paths.REPOSITORY / "README.md",
        }
        self._launch("xdg-open", str(files[name]))

    @pyqtSlot()
    def openMouseSettings(self) -> None:
        self._launch("systemsettings", "kcm_mouse")

    def _launch(self, *command: str) -> None:
        try:
            subprocess.Popen(command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except OSError as error:
            self._jobs.complain(str(error))
