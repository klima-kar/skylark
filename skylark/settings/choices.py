from urllib.parse import urlsplit

from PyQt6.QtCore import QObject, pyqtProperty, pyqtSignal

from skylark import config, i18n, languages
from skylark.desktop import browser
from skylark.settings.jobs import Jobs
from skylark.settings.preferences import Preferences
from skylark.settings.texts import tr
from skylark.speech import recorder

SPOKEN_LANGUAGES = {
    "en": "English",
    "pl": "Polish",
    "de": "German",
    "uk": "Ukrainian",
    "cs": "Czech",
    "es": "Spanish",
    "fr": "French",
    "it": "Italian",
}
SEARCH_ENGINE_LABELS = {"duckduckgo": "DuckDuckGo"}

Option = dict[str, str]


def option(identifier: str, label: str) -> Option:
    return {"id": identifier, "label": label}


def language_name(code: str) -> str:
    return tr(SPOKEN_LANGUAGES.get(code, code))


class Choices(QObject):
    language_changed = pyqtSignal()
    microphones_changed = pyqtSignal()

    def __init__(self, jobs: Jobs, settings: Preferences) -> None:
        super().__init__()
        self._settings = settings
        self._microphones: list[tuple[str, str]] = []
        settings.language_changed.connect(self.language_changed)
        settings.language_changed.connect(self.microphones_changed)
        jobs.start(recorder.microphones, self._show_microphones)

    @pyqtProperty("QVariantList", notify=language_changed)
    def programLanguages(self) -> list[Option]:
        names = languages.available()
        system = tr("As in the system ({language})", language=names[i18n.system_language()])
        return [option("auto", system), *(option(code, name) for code, name in names.items())]

    @pyqtProperty("QVariantList", notify=language_changed)
    def spokenLanguages(self) -> list[Option]:
        program_language = self._settings.config.ui
        known = program_language if program_language in SPOKEN_LANGUAGES else languages.SOURCE
        named = [option(code, language_name(code)) for code in SPOKEN_LANGUAGES]
        return [
            option("", tr("As in the program ({language})", language=language_name(known))),
            *sorted(named, key=lambda language: language["label"]),
            option(config.DETECT_LANGUAGE, tr("Detect it each time")),
        ]

    @pyqtProperty("QVariantList", notify=microphones_changed)
    def microphones(self) -> list[Option]:
        chosen = self._settings.config.microphone
        options = [option("", tr("System default")), *(option(*found) for found in self._microphones)]
        if self._microphones and chosen not in [known["id"] for known in options]:
            options.append(option(chosen, tr("Unplugged: the default is used")))
        return options

    @pyqtProperty("QVariantList", notify=language_changed)
    def browsers(self) -> list[Option]:
        default = browser.default_browser()
        system = tr("The default one ({name})", name=default.label) if default else tr("The system's default")
        installed = [known for known in browser.BROWSERS if known.command]
        return [option("auto", system), *(option(known.name, known.label) for known in installed)]

    @pyqtProperty("QVariantList", constant=True)
    def searchEngines(self) -> list[Option]:
        options = [
            option(name, SEARCH_ENGINE_LABELS.get(name, name.capitalize())) for name in config.SEARCH_ENGINES
        ]
        chosen = self._settings.config.search_engine
        if chosen not in config.SEARCH_ENGINES:
            options.append(option(chosen, urlsplit(chosen).netloc or chosen))
        return options

    def _show_microphones(self, found: list[tuple[str, str]]) -> None:
        self._microphones = found
        self.microphones_changed.emit()
