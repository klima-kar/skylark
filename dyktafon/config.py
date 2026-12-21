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

DEFAULT_TOML = """\
# Dyktafon: hold the mouse's DPI button, speak, let go; the text is typed at the cursor.
# Changes take effect after "Przeładuj ustawienia" in the tray menu (or a restart).

# Whisper's language: "pl", "en", ... or "auto"
language = "pl"

# Where Whisper runs: "auto" (GPU when free, else CPU), "gpu" or "cpu"
mode = "auto"

# Models: "large-v3" (best for Polish, ~1 s, ~5.4 GB VRAM), "large-v3-turbo" (fast, ~2.8 GB VRAM).
# The GPU takes gpu_model when it fits in free VRAM, else gpu_fallback_model, else the CPU runs cpu_model.
gpu_model = "large-v3"
gpu_fallback_model = "large-v3-turbo"
cpu_model = "large-v3-turbo"

# Unload the model after this many minutes without dictation (frees VRAM / RAM)
idle_unload_minutes = 30

# Free VRAM left over after loading, in GB: below it the GPU is skipped (a game needs it)
gpu_reserve_gb = 1.5

# A hint for style and spelling
prompt = "Dyktowany tekst z poprawną interpunkcją i polskimi znakami."
# Names and terms Whisper should spell your way (added to the prompt)
vocabulary = ["Claude Code", "Solaar", "GitHub", "gpu-tools", "VRAM", "DPI"]
# faster-whisper hotwords (on your recordings they helped less than vocabulary)
hotwords = []

beam_size = 1

# Type phrase by phrase while you speak: a pause of phrase_pause_ms ends a phrase.
# "gpu" = only when Whisper runs on the GPU (on the CPU each pass takes ~4 s), "always", "never"
stream = "gpu"
phrase_pause_ms = 320

# Keep the last recordings (WAV in ~/.local/state/dyktafon/clips) to tune models; 0 = none
keep_clips = 40

# Ctrl + button: the dictation starts a thread in the T3 Code voice-assistant project instead of
# being typed. A notification gives assistant_confirm_seconds to cancel (0 = send at once).
assistant_enabled = true
# T3 knows the project by this path: a symlink to ~/Code/dyktafon/asystent (one project, one repo)
assistant_project = "~/Code/asystent"
assistant_provider = "claudeAgent"
assistant_model = "claude-haiku-5-5"
assistant_options = ["effort=low"]
assistant_confirm_seconds = 0
# Modifiers held with the button: "ctrl", "shift" or "alt". New thread / continue the last one.
assistant_new_key = "ctrl"
assistant_continue_key = "shift"

# The assistant sees the monitor under the cursor when you give it a command (and can look again,
# draw on the screen, click and type). Only these monitors exist for it.
screen_share = true
desk_screens = ["DP-2", "DP-1"]

# Read the voice assistant's replies aloud (Piper, local CPU). Speed 1 = normal, 2 = twice as fast.
tts_enabled = true
tts_voice = "~/.local/share/dyktafon/tts/piper-voices/pl_PL-justyna_wg_glos-medium.onnx"
tts_speed = 2.0
# Loudness of spoken replies, 0.1–1 (a perceptual scale; 0.6 is moderate)
tts_volume = 0.6

# Typing: a space after each dictation (so the next one joins on), ms between keys
trailing_space = true
type_delay_ms = 0.8

# A short sound when recording starts and stops
sounds = true
sound_volume = 0.25

# Shorter presses are ignored (a tap); longer recordings stop by themselves
min_record_seconds = 0.35
max_record_seconds = 120
"""


@dataclass
class Config:
    language: str = "pl"
    mode: str = "auto"
    gpu_model: str = "large-v3"
    gpu_fallback_model: str = "large-v3-turbo"
    cpu_model: str = "large-v3-turbo"
    idle_unload_minutes: float = 30
    gpu_reserve_gb: float = 1.5
    prompt: str = "Dyktowany tekst z poprawną interpunkcją i polskimi znakami."
    vocabulary: list[str] = field(default_factory=list)
    hotwords: list[str] = field(default_factory=list)
    beam_size: int = 1
    stream: str = "gpu"
    phrase_pause_ms: float = 320
    keep_clips: int = 40
    assistant_enabled: bool = True
    assistant_project: str = "~/Code/asystent"
    assistant_provider: str = "claudeAgent"
    assistant_model: str = "claude-haiku-5-5"
    assistant_options: list[str] = field(default_factory=lambda: ["effort=low"])
    assistant_confirm_seconds: float = 0
    assistant_new_key: str = "ctrl"
    assistant_continue_key: str = "shift"
    t3_cli: str = "~/.local/bin/t3"
    screen_share: bool = True
    desk_screens: list[str] = field(default_factory=lambda: ["DP-2", "DP-1"])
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
    image: str = "localhost/gpu-tools-whisper"
    models_dir: str = "~/.cache/gpu-tools/models"
    cpu_python: str = "~/.local/share/dyktafon/venv/bin/python"
    gpu_tools_gpu_lock: str = "~/.cache/gpu-tools/gpu.lock"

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
        CONFIG_FILE.write_text(DEFAULT_TOML, encoding="utf-8")
    try:
        data = tomllib.loads(CONFIG_FILE.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError) as e:
        return Config(), f"{CONFIG_FILE}: {e}"
    known = {f.name for f in fields(Config)}
    cfg = Config(**{k: v for k, v in data.items() if k in known})
    unknown = sorted(set(data) - known)
    return cfg, (f"nieznane ustawienia: {', '.join(unknown)}" if unknown else None)
