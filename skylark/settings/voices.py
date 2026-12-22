from typing import Any

from PyQt6.QtCore import QObject, pyqtProperty, pyqtSignal, pyqtSlot

from skylark import paths
from skylark.settings.choices import language_name
from skylark.settings.downloads import Downloads
from skylark.settings.jobs import Jobs
from skylark.settings.preferences import Preferences
from skylark.settings.service import Service
from skylark.settings.texts import tr
from skylark.setup import downloads as fetch
from skylark.voice.voices import VOICES, default_for, language_of


class Voices(QObject):
    changed = pyqtSignal()
    chosen_changed = pyqtSignal()

    def __init__(self, jobs: Jobs, settings: Preferences, service: Service, downloads: Downloads) -> None:
        super().__init__()
        self._jobs = jobs
        self._settings = settings
        self._service = service
        self._downloads = downloads
        settings.changed.connect(self.chosen_changed)
        settings.language_changed.connect(self.changed)
        settings.spoken_language_changed.connect(self._follow_spoken_language)
        for signal in (self.changed, self.chosen_changed):
            downloads.finished.connect(signal)

    @pyqtProperty("QVariantList", notify=changed)
    def all(self) -> list[dict[str, Any]]:
        on_disk = {path.stem for path in paths.VOICES_DIR.glob("*.onnx")}
        own = sorted(on_disk - set(VOICES))
        names = dict.fromkeys([*VOICES, *own, self._chosen_name()])
        return [self._described(name, on_disk) for name in names]

    @pyqtProperty("QVariantMap", notify=chosen_changed)
    def chosen(self) -> dict[str, Any]:
        name = self._chosen_name()
        return {
            "id": name if self._settings.config.tts_voice else "",
            "name": name,
            "label": _label(name),
            "language": self._settings.config.user_language,
            "installed": self._settings.config.voice_path.exists(),
        }

    @pyqtSlot(str)
    def pick(self, name: str) -> None:
        wanted = name or default_for(self._settings.config.user_language)
        if (paths.VOICES_DIR / f"{wanted}.onnx").exists():
            self._service.setAndHear("tts_voice", name)
        elif not name:
            self._settings.set("tts_voice", "")
            self.download(wanted)

    @pyqtSlot(str)
    def download(self, name: str) -> None:
        self._downloads.start(
            name, paths.VOICES_DIR, lambda: fetch.voice(name), lambda: self._use_downloaded(name)
        )

    def _use_downloaded(self, name: str) -> None:
        follows_language = not self._settings.config.tts_voice and self._chosen_name() == name
        self.pick("" if follows_language else name)
        self._service.reload_and_speak()

    def _follow_spoken_language(self, language_before: str) -> None:
        config = self._settings.config
        if config.tts_voice and config.voice_language == language_before:
            self._settings.put("tts_voice", "")
            self._settings.announce()
        name = self._chosen_name()
        if config.tts_enabled and not config.voice_path.exists() and name in VOICES:
            self._jobs.say(tr("Downloading the voice {name}.", name=_label(name)))
            self.download(name)

    def _chosen_name(self) -> str:
        return self._settings.config.voice_path.stem

    def _described(self, name: str, on_disk: set[str]) -> dict[str, Any]:
        code = language_of(name)
        is_chosen = name == self._chosen_name()
        return {
            "id": name,
            "label": _label(name),
            "language": language_name(code),
            "code": code,
            "installed": name in on_disk or (is_chosen and self._settings.config.voice_path.exists()),
        }


def _label(name: str) -> str:
    if name in VOICES:
        return VOICES[name].label
    speaker = name.split("-")[1:2] or [name]
    return speaker[0].replace("_", " ").capitalize() or name
