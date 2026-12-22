"""Settings: ~/.config/dyktafon/config.toml over the defaults below."""

from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass, field, fields
from pathlib import Path

CONFIG_DIR = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "dyktafon"
CONFIG_FILE = CONFIG_DIR / "config.toml"
RUNTIME_DIR = Path(os.environ.get("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")) / "dyktafon"
SOCKET = RUNTIME_DIR / "dyktafon.sock"
STATE_DIR = Path(os.environ.get("XDG_STATE_HOME", Path.home() / ".local/state")) / "dyktafon"
HISTORY_FILE = STATE_DIR / "history.jsonl"
WORKER = Path(__file__).with_name("worker.py")

MODEL_REPOS = {
    "large-v3-turbo": "models--mobiuslabsgmbh--faster-whisper-large-v3-turbo",
    "large-v3": "models--Systran--faster-whisper-large-v3",
    "large-v2": "models--Systran--faster-whisper-large-v2",
}
# VRAM the model takes on the GPU (measured with CT2_CUDA_ALLOCATOR=cub_caching), in GB.
MODEL_VRAM_GB = {"large-v3-turbo": 2.8, "large-v3": 5.4, "large-v2": 5.4}

# The defaults with comments: copied to config.toml on the first start.
EXAMPLE = Path(__file__).parent.parent / "config.example.toml"


@dataclass
class Config:
    language: str = "pl"
    mode: str = "auto"
    gpu_model: str = "large-v3"
    gpu_fallback_model: str = "large-v3-turbo"
    cpu_model: str = "large-v3-turbo"
    idle_unload_minutes: float = 30
    gpu_reserve_gb: float = 1.5
    assistant_prompt: str = "Polecenie dla asystenta głosowego."
    assistant_vocabulary: list[str] = field(default_factory=list)
    prompt: str = "Dyktowany tekst z poprawną interpunkcją i polskimi znakami."
    vocabulary: list[str] = field(default_factory=list)
    hotwords: list[str] = field(default_factory=list)
    beam_size: int = 1
    stream: str = "gpu"
    phrase_pause_ms: float = 320
    keep_clips: int = 40
    assistant_enabled: bool = True
    assistant_project: str = str(Path(__file__).parent.parent / "asystent")
    assistant_provider: str = "claudeAgent"
    assistant_model: str = "claude-sonnet-5-6"
    assistant_options: list[str] = field(default_factory=lambda: ["effort=low"])
    assistant_confirm_seconds: float = 0
    assistant_new_key: str = "ctrl"
    assistant_continue_key: str = "shift"
    t3_cli: str = "~/.local/bin/t3"
    t3_appimage: str = "~/Applications/t3code/T3-Code-x86_64.AppImage"
    browser: str = "auto"
    browser_history: bool = True
    places: dict[str, str] = field(default_factory=dict)
    screen_share: bool = True
    quick_commands: bool = True
    hud: bool = True
    accessibility: bool = True
    desk_screens: list[str] = field(default_factory=list)
    tts_enabled: bool = True
    tts_voice: str = "~/.local/share/dyktafon/tts/piper-voices/pl_PL-justyna_wg_glos-medium.onnx"
    tts_speed: float = 2.0
    tts_volume: float = 0.6
    tts_python: str = "~/.local/share/dyktafon/tts/piper-venv/bin/python"
    tts_max_wait_minutes: float = 20
    trailing_space: bool = True
    type_delay_ms: float = 0.8
    sounds: bool = True
    sound_volume: float = 0.25
    min_record_seconds: float = 0.35
    max_record_seconds: float = 120
    cpu_threads: int = 8
    image: str = "localhost/dyktafon-whisper"
    models_dir: str = "~/.cache/dyktafon/models"
    cpu_python: str = "~/.local/share/dyktafon/venv/bin/python"
    gpu_lock: str = ""

    @property
    def models_path(self) -> Path:
        return Path(self.models_dir).expanduser()

    def model_path(self, name: str) -> Path | None:
        """The local snapshot of a model (no downloads), or None."""
        if Path(name).expanduser().is_dir():
            return Path(name).expanduser()
        repo = self.models_path / MODEL_REPOS.get(name, name)
        snaps = sorted((repo / "snapshots").glob("*/model.bin"))
        return snaps[-1].parent if snaps else None


def load() -> tuple[Config, str | None]:
    """The settings and an error message if the file could not be read (defaults are used)."""
    if not CONFIG_FILE.exists():
        CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        CONFIG_FILE.write_text(EXAMPLE.read_text(encoding="utf-8"), encoding="utf-8")
    try:
        data = tomllib.loads(CONFIG_FILE.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError) as e:
        return Config(), f"{CONFIG_FILE}: {e}"
    known = {f.name for f in fields(Config)}
    cfg = Config(**{k: v for k, v in data.items() if k in known})
    unknown = sorted(set(data) - known)
    return cfg, (f"nieznane ustawienia: {', '.join(unknown)}" if unknown else None)
