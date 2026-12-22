from functools import partial
from typing import Any

from PyQt6.QtCore import QCoreApplication, QObject, QTimer, QTranslator, pyqtProperty, pyqtSignal, pyqtSlot
from PyQt6.QtQml import QJSValue

from skylark import config, i18n, languages, paths
from skylark.settings.jobs import Jobs
from skylark.settings.texts import tr

WINDOW_SHOWN_MS = 400
FILE_CHECK_MS = 1000


class Preferences(QObject):
    changed = pyqtSignal()
    stored = pyqtSignal()
    language_changed = pyqtSignal()
    spoken_language_changed = pyqtSignal(str)

    def __init__(self, jobs: Jobs) -> None:
        super().__init__()
        self._jobs = jobs
        self.config, problem = config.load()
        if problem:
            QTimer.singleShot(WINDOW_SHOWN_MS, partial(jobs.complain, str(problem)))
        self._translation = _Translation(self)
        self._translation.follow()
        self._last_edit = _edit_time()
        self.file_check = QTimer(self, interval=FILE_CHECK_MS)
        self.file_check.timeout.connect(self.reload_if_edited)
        self.file_check.start()

    @pyqtProperty("QVariantMap", notify=changed)
    def values(self) -> dict[str, Any]:
        return dict(vars(self.config))

    @pyqtProperty("QVariantMap", notify=changed)
    def styleHint(self) -> dict[str, str]:
        defaults = {words["style"] for words in languages.every("dictation").values()}
        own = "" if self.config.prompt in defaults else self.config.prompt
        return {"own": own, "default": "" if own else self.config.style}

    @pyqtSlot(str, "QVariant")
    def set(self, name: str, value: Any) -> None:
        spoken_before = self.config.user_language
        if not self.put(name, value):
            return
        self.announce()
        if self.config.user_language != spoken_before:
            self.spoken_language_changed.emit(spoken_before)

    def put(self, name: str, value: Any) -> bool:
        value = _as_declared(name, value)
        if getattr(self.config, name) == value:
            return True
        try:
            self.store(name, value)
        except (OSError, ValueError, TypeError) as error:
            self._jobs.complain(tr("The setting was not saved: {error}", error=error))
            self.announce()
            return False
        return True

    def store(self, name: str, value: Any) -> None:
        config.write(name, value)
        setattr(self.config, name, value)
        self._last_edit = _edit_time()
        self.stored.emit()

    def announce(self) -> None:
        i18n.use(self.config.ui_language)
        if self._translation.follow():
            self.language_changed.emit()
        self.changed.emit()

    def reload_if_edited(self) -> None:
        if _edit_time() == self._last_edit:
            return
        self._last_edit = _edit_time()
        edited, problem = config.load()
        if problem is None or problem.readable:
            self.config = edited
        self.announce()


class _Translation:
    def __init__(self, owner: QObject) -> None:
        self._owner = owner
        self._language = ""
        self._translator: QTranslator | None = None
        self._data_read_by_translator = b""

    def follow(self) -> bool:
        if self._language == i18n.current():
            return False
        self._language = i18n.current()
        if self._translator:
            QCoreApplication.removeTranslator(self._translator)
        self._data_read_by_translator = i18n.compiled_for_qt(self._language)
        self._translator = QTranslator(self._owner)
        self._translator.loadFromData(self._data_read_by_translator)
        QCoreApplication.installTranslator(self._translator)
        return True


def _as_declared(name: str, value: Any) -> Any:
    if isinstance(value, QJSValue):
        value = value.toVariant()
    match getattr(config.Config(), name):
        case bool():
            return value
        case int():
            return round(float(value))
        case float():
            return round(float(value), 3)
        case list():
            return [str(item) for item in value or []]
        case _:
            return value


def _edit_time() -> float:
    try:
        return paths.CONFIG_FILE.stat().st_mtime
    except OSError:
        return 0
