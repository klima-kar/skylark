from typing import Any

from PyQt6.QtCore import QObject, pyqtProperty, pyqtSignal, pyqtSlot

from skylark.settings.downloads import Downloads
from skylark.settings.jobs import Jobs
from skylark.settings.preferences import Preferences
from skylark.settings.texts import tr
from skylark.setup import downloads as fetch
from skylark.speech import gpu
from skylark.speech.models import MODELS


class Recognition(QObject):
    changed = pyqtSignal()
    language_changed = pyqtSignal()

    def __init__(self, jobs: Jobs, settings: Preferences, downloads: Downloads) -> None:
        super().__init__()
        self._jobs = jobs
        self._settings = settings
        self._downloads = downloads
        settings.language_changed.connect(self.language_changed)
        settings.language_changed.connect(self.changed)
        downloads.finished.connect(self.changed)

    @pyqtProperty("QVariantList", notify=changed)
    def models(self) -> list[dict[str, Any]]:
        character = {
            "large-v3": tr("the most accurate"),
            "large-v3-turbo": tr("the fastest"),
            "large-v2": tr("older"),
        }
        return [
            {
                "id": name,
                "label": name,
                "character": character[name],
                "diskGb": model.download_gb,
                "cardGb": model.vram_gb,
                "installed": self._settings.config.model_path(name) is not None,
            }
            for name, model in MODELS.items()
        ]

    @pyqtProperty(str, notify=language_changed)
    def graphicsCard(self) -> str:
        runtime = gpu.runtime(self._settings.config.gpu_runtime)
        if runtime is None:
            return tr("There is no AMD card with ROCm and no NVIDIA card. Whisper runs on the processor.")
        maker = "AMD (ROCm)" if runtime == "docker" else "NVIDIA (CUDA)"
        memory = gpu.vram_gb()
        return maker + (tr(", {size:.0f} GB of memory", size=memory[1]) if memory else "")

    @pyqtSlot(str)
    def download(self, name: str) -> None:
        config = self._settings.config
        self._downloads.start(
            name,
            config.models_path,
            lambda: fetch.whisper(config, name),
            lambda: self._jobs.say(tr("The model {name} is here.", name=name)),
        )
