"""Settings: ~/.config/dyktafon/config.toml over the defaults below."""

from __future__ import annotations

import json
import os
import tempfile
import tomllib
from dataclasses import dataclass, field, fields
from pathlib import Path

from . import i18n
from .i18n import tr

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
REPO = Path(__file__).parent.parent
EXAMPLE = REPO / "config.example.toml"
DATA_DIR = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local/share")) / "dyktafon"
VOICES_DIR = DATA_DIR / "tts/piper-voices"
# What the settings left empty mean in each language (others use the English ones). A style hint in the
# language spoken is what makes Whisper punctuate; the words are the ones commands are made of.
STYLE = {"en": "Dictated text with correct punctuation and capitalization.",
         "pl": "Dyktowany tekst z poprawną interpunkcją i polskimi znakami.", "": ""}
COMMAND_STYLE = {"en": "A command for the voice assistant.", "pl": "Polecenie dla asystenta głosowego.", "": ""}
COMMAND_WORDS = {
    "en": ["open", "scroll down", "move the window", "click", "screenshot", "Firefox", "Chrome", "YouTube", "yes", "no"],
    "pl": ["otwórz", "przescrolluj", "przenieś okno", "kliknij", "zrzut ekranu", "Firefox", "Chrome", "YouTube", "tak", "nie"],
    "": ["Firefox", "Chrome", "YouTube"]}


# "search the web for…": the address the words are added to.
SEARCH = {"google": "https://www.google.com/search?q=", "duckduckgo": "https://duckduckgo.com/?q=", "bing": "https://www.bing.com/search?q=",
          "startpage": "https://www.startpage.com/sp/search?query=", "ecosia": "https://www.ecosia.org/search?q=",
          "kagi": "https://kagi.com/search?q="}


@dataclass
class Config:
    ui_language: str = "auto"
    language: str = ""
    mode: str = "auto"
    gpu_model: str = "large-v3"
    gpu_fallback_model: str = "large-v3-turbo"
    cpu_model: str = "large-v3-turbo"
    idle_unload_minutes: float = 30
    gpu_reserve_gb: float = 1.5
    assistant_prompt: str = ""
    assistant_vocabulary: list[str] = field(default_factory=list)
    prompt: str = ""
    vocabulary: list[str] = field(default_factory=list)
    hotwords: list[str] = field(default_factory=list)
    beam_size: int = 1
    stream: str = "gpu"
    phrase_pause_ms: float = 320
    keep_clips: int = 0
    assistant_enabled: bool = True
    assistant_project: str = str(Path(__file__).parent.parent / "asystent")
    assistant_provider: str = "claudeAgent"
    assistant_model: str = "claude-sonnet-5-6"
    assistant_options: list[str] = field(default_factory=lambda: ["effort=low"])
    assistant_confirm_seconds: float = 0
    assistant_new_key: str = "ctrl"
    assistant_continue_key: str = "shift"
    t3_cli: str = ""
    shortcut_dictate: str = ""
    shortcut_new: str = ""
    shortcut_continue: str = ""
    shortcut_hold: bool = True
    browser: str = "auto"
    browser_history: bool = True
    search_engine: str = "google"
    places: dict[str, str] = field(default_factory=dict)
    screen_share: bool = True
    quick_commands: bool = True
    hud: bool = True
    accessibility: bool = True
    desk_screens: list[str] = field(default_factory=list)
    tts_enabled: bool = True
    speak_replies: str = "needed"
    tts_voice: str = ""
    tts_speed: float = 1.0
    tts_volume: float = 0.6
    tts_python: str = "~/.local/share/dyktafon/tts/piper-venv/bin/python"
    tts_max_wait_minutes: float = 20
    trailing_space: bool = True
    type_delay_ms: float = 0.8
    microphone: str = ""
    sounds: bool = True
    sound_volume: float = 0.25
    min_record_seconds: float = 0.35
    max_record_seconds: float = 120
    cpu_threads: int = 8
    gpu_runtime: str = "auto"
    image: str = "localhost/dyktafon-whisper"
    models_dir: str = "~/.cache/dyktafon/models"
    cpu_python: str = "~/.local/share/dyktafon/venv/bin/python"
    gpu_lock: str = ""

    # ---- settings left empty follow the language ----

    @property
    def ui(self) -> str:
        """The language of the program's texts."""
        return self.ui_language if self.ui_language in i18n.languages() else i18n.system()

    @property
    def spoken(self) -> str:
        """What Whisper listens for: a language's code or "auto"."""
        return self.language or self.ui

    @property
    def user_language(self) -> str:
        """The language the user speaks, as far as the settings tell."""
        return self.ui if self.spoken == "auto" else self.spoken

    def _by_language(self, table: dict):
        """English is a hint for English only: in another language it would pull Whisper towards it."""
        return table[self.spoken if self.spoken in table else ""]

    @property
    def style(self) -> str:
        """Whisper's style hint; one of ours in another language than spoken now does not count as chosen."""
        return self.prompt if self.prompt not in STYLE.values() else self._by_language(STYLE)

    @property
    def command_style(self) -> str:
        return self.assistant_prompt if self.assistant_prompt not in COMMAND_STYLE.values() else self._by_language(COMMAND_STYLE)

    @property
    def command_words(self) -> list[str]:
        """The user's words last: Whisper keeps the end of a long prompt."""
        return list(dict.fromkeys([*self._by_language(COMMAND_WORDS), *self.assistant_vocabulary, *self.places]))

    @property
    def voice(self) -> str:
        """The voice in use, by its name or path."""
        return self.tts_voice or default_voice(self.user_language)

    @property
    def voice_language(self) -> str:
        """What is said aloud is worded in the voice's language."""
        return self.voice_path.stem.split("_")[0].lower()

    @property
    def voice_path(self) -> Path:
        """The voice's file: ``voice`` is a name in VOICES_DIR or a path."""
        path = Path(self.voice).expanduser()
        return path if path.is_absolute() else VOICES_DIR / f"{path.name.removesuffix('.onnx')}.onnx"

    def in_effect(self) -> dict:
        """Every setting as it works now: what was left empty changes with the language."""
        return {**self.__dict__, **{k: getattr(self, k) for k in (
            "ui", "spoken", "user_language", "style", "command_style", "command_words", "voice_path")}}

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


def default_voice(language: str) -> str:
    from .fetch import VOICES

    return next((n for n, v in VOICES.items() if v[0] == language), None) or next(n for n, v in VOICES.items() if v[0] == "en")


class Unknown(str):
    """The file was read; only some names in it mean nothing."""


def load() -> tuple[Config, str | None]:
    """The settings and an error message if the file could not be read (defaults are used)."""
    if not CONFIG_FILE.exists():
        CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        CONFIG_FILE.write_text(EXAMPLE.read_text(encoding="utf-8"), encoding="utf-8")
    try:
        data = tomllib.loads(CONFIG_FILE.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError) as e:
        i18n.use("auto")
        return Config(), f"{CONFIG_FILE}: {e}"
    known = {f.name for f in fields(Config)}
    cfg = Config(**{k: v for k, v in data.items() if k in known})
    i18n.use(cfg.ui_language)
    unknown = sorted(set(data) - known)
    return cfg, (Unknown(tr("unknown settings: {names}", names=", ".join(unknown))) if unknown else None)


# ---- writing, with the file's comments kept --------------------------------------------------------


def toml(value) -> str:
    """A setting's value as TOML."""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, float):
        return f"{value:g}"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, str):
        return json.dumps(value, ensure_ascii=False)
    if isinstance(value, (list, tuple)):
        return "[" + ", ".join(toml(v) for v in value) + "]"
    raise TypeError(f"{type(value).__name__} is not a setting")


def _save(lines: list[str]) -> None:
    text = "\n".join(lines).rstrip("\n") + "\n"
    tomllib.loads(text)  # never write a file that cannot be read back
    path = CONFIG_FILE.resolve()  # ~/.config holds a link into the repo
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".config-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text)
        os.chmod(tmp, path.stat().st_mode & 0o777 if path.exists() else 0o644)
        os.replace(tmp, path)
    except BaseException:
        os.unlink(tmp)
        raise


def _lines() -> list[str]:
    if not CONFIG_FILE.exists():
        load()
    return CONFIG_FILE.read_text(encoding="utf-8").splitlines()


def _value_end(lines: list[str], start: int, stop: int) -> int:
    """Where the ``key = value`` that begins at ``start`` ends (a list may span lines)."""
    for end in range(start + 1, stop + 1):
        try:
            tomllib.loads("\n".join(lines[start:end]))
            return end
        except tomllib.TOMLDecodeError:
            continue
    return start + 1


def _tables(lines: list[str]) -> list[int]:
    """The lines that open a table. Not every ``[`` does: a list's items may start with one."""
    out, i = [], 0
    while i < len(lines):
        line = lines[i].strip()
        if line.startswith("["):
            out.append(i)
            i += 1
        elif not line or line.startswith("#"):
            i += 1
        else:
            i = _value_end(lines, i, len(lines))
    return out


def write(key: str, value) -> None:
    """Change one setting in config.toml."""
    lines = _lines()
    # Tables ([places]) come last in TOML: settings stay above the first one.
    top = next(iter(_tables(lines)), len(lines))
    new = f"{key} = {toml(value)}"
    i = 0
    while i < top:
        line = lines[i].strip()
        if not line or line.startswith("#"):
            i += 1
            continue
        end = _value_end(lines, i, top)
        if line.split("=", 1)[0].strip() == key:
            lines[i:end] = [new]
            break
        i = end
    else:
        # above the comment that introduces the first table
        while top and top < len(lines) and lines[top - 1].lstrip().startswith("#"):
            top -= 1
        at = top
        while at and not lines[at - 1].strip():
            at -= 1
        lines[at:top] = [new, ""] if top < len(lines) else [new]
    _save(lines)


def write_table(name: str, values: dict[str, str]) -> None:
    """Replace the entries of one table; the comments inside it stay."""
    lines, body = _lines(), [f"{toml(k)} = {toml(v)}" for k, v in values.items()]
    tables = _tables(lines)
    start = next((i for i in tables if lines[i].split("#")[0].strip() == f"[{name}]"), None)
    if start is None:
        lines += ["", f"[{name}]", *body]
    else:
        end = next((i for i in tables if i > start), len(lines))
        kept = [line for line in lines[start + 1:end] if line.lstrip().startswith("#")]
        lines[start + 1:end] = [*kept, *body, *([""] if end < len(lines) else [])]
    _save(lines)
