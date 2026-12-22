from collections.abc import Callable
from pathlib import Path
from typing import Any

from PyQt6.QtCore import QObject, pyqtProperty, pyqtSignal, pyqtSlot

from skylark import client, paths
from skylark.assistant.memory import TITLE, Memory
from skylark.assistant.routines import Routines
from skylark.settings.jobs import Jobs
from skylark.settings.preferences import Preferences
from skylark.settings.texts import tr

BULLET = "- "
ROUTINE_SECONDS = 30
TELLING_PARTS_OF_A_STEP = ("app", "window", "query", "url", "name", "text", "combo", "level", "seconds")


class Knowledge(QObject):
    changed = pyqtSignal()
    places_changed = pyqtSignal()

    def __init__(self, jobs: Jobs, settings: Preferences) -> None:
        super().__init__()
        self._jobs = jobs
        self._settings = settings
        settings.changed.connect(self.places_changed)

    @pyqtProperty("QVariantList", notify=places_changed)
    def places(self) -> list[dict[str, str]]:
        return [{"name": name, "url": url} for name, url in self._settings.config.places.items()]

    @pyqtProperty("QVariantList", notify=changed)
    def facts(self) -> list[str]:
        return Memory(self._memory_file()).facts()

    @pyqtProperty("QVariantList", notify=changed)
    def routines(self) -> list[dict[str, str]]:
        routines = Routines(paths.ROUTINES_FILE).all()
        return [{"name": name, "steps": _summary(steps)} for name, steps in routines.items()]

    @pyqtSlot(str, str)
    def addPlace(self, name: str, url: str) -> None:
        self._store_places({**self._settings.config.places, name.strip(): _address(url)})

    @pyqtSlot(str, str, str)
    def changePlace(self, old_name: str, name: str, url: str) -> None:
        changed = {}
        for known, address in self._settings.config.places.items():
            if known == old_name:
                changed[name.strip()] = _address(url)
            else:
                changed[known] = address
        self._store_places(changed)

    @pyqtSlot(str)
    def removePlace(self, name: str) -> None:
        places = self._settings.config.places
        self._store_places({known: url for known, url in places.items() if known != name})

    @pyqtSlot(str)
    def addFact(self, text: str) -> None:
        self._edit_memory(lambda lines: lines.append(_fact(text)))

    @pyqtSlot(int, str)
    def changeFact(self, index: int, text: str) -> None:
        def replace(lines: list[str]) -> None:
            lines[_line_of_fact(lines, index)] = _fact(text)

        self._edit_memory(replace)

    @pyqtSlot(int)
    def forgetFact(self, index: int) -> None:
        self._edit_memory(lambda lines: lines.pop(_line_of_fact(lines, index)))

    @pyqtSlot(str)
    def runRoutine(self, name: str) -> None:
        self._tell_about_routine("run", name)

    @pyqtSlot(str)
    def removeRoutine(self, name: str) -> None:
        self._tell_about_routine("delete", name)

    def _store_places(self, places: dict[str, str]) -> None:
        try:
            self._settings.store("places", places)
        except (OSError, ValueError) as error:
            self._jobs.complain(tr("The pages were not saved: {error}", error=error))
            return
        self._settings.announce()

    def _memory_file(self) -> Path:
        return Path(self._settings.config.assistant_project).expanduser() / "MEMORY.local.md"

    def _edit_memory(self, edit: Callable[[list[str]], Any]) -> None:
        file = self._memory_file()
        try:
            lines = file.read_text(encoding="utf-8").splitlines() if file.exists() else [TITLE, ""]
            edit(lines)
            file.write_text("\n".join(lines) + "\n", encoding="utf-8")
        except (OSError, IndexError) as error:
            self._jobs.complain(tr("The memory was not saved: {error}", error=error))
        self.changed.emit()

    def _tell_about_routine(self, operation: str, name: str) -> None:
        def show(reply: client.Message | None) -> None:
            if not reply or not reply.get("ok"):
                error = (reply or {}).get("error")
                self._jobs.complain(str(error or tr("The service is not running.")))
            self.changed.emit()

        message = {"cmd": "routine", "op": operation, "name": name}
        self._jobs.start(lambda: client.send(message, timeout=ROUTINE_SECONDS), show)


def _address(url: str) -> str:
    url = url.strip()
    return url if "://" in url else f"https://{url}"


def _fact(text: str) -> str:
    return BULLET + " ".join(text.split())


def _line_of_fact(lines: list[str], index: int) -> int:
    return [number for number, line in enumerate(lines) if line.startswith(BULLET)][index]


def _summary(steps: list[Any]) -> str:
    parts = [_telling_part(step) for step in steps if isinstance(step, dict)]
    return " · ".join(dict.fromkeys(part for part in parts if part))


def _telling_part(step: dict[str, Any]) -> str:
    if windows := step.get("windows"):
        return " · ".join(dict.fromkeys(_short_name(window["app"]) for window in windows))
    values = (step.get(name) for name in TELLING_PARTS_OF_A_STEP)
    return next((str(value) for value in values if value not in (None, "")), "")


def _short_name(app: str) -> str:
    return app.rsplit(".", 1)[-1].capitalize()
