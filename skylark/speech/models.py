from dataclasses import dataclass


@dataclass(frozen=True)
class Model:
    repository: str
    download_gb: float
    vram_gb: float

    @property
    def cache_folder(self) -> str:
        return f"models--{self.repository.replace('/', '--')}"


MODELS = {
    "large-v3-turbo": Model("mobiuslabsgmbh/faster-whisper-large-v3-turbo", download_gb=1.6, vram_gb=2.8),
    "large-v3": Model("Systran/faster-whisper-large-v3", download_gb=3.1, vram_gb=5.4),
    "large-v2": Model("Systran/faster-whisper-large-v2", download_gb=3.1, vram_gb=5.4),
}
