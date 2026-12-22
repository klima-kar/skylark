import json
import tempfile
import tomllib
from dataclasses import dataclass, field, fields
from pathlib import Path
from typing import Any

from skylark import i18n, languages, paths
from skylark.i18n import tr
from skylark.speech.models import MODELS
from skylark.voice import voices

SEARCH_ENGINES = {
    "google": "https://www.google.com/search?q=",
    "duckduckgo": "https://duckduckgo.com/?q=",
    "bing": "https://www.bing.com/search?q=",
    "startpage": "https://www.startpage.com/sp/search?query=",
    "ecosia": "https://www.ecosia.org/search?q=",
    "kagi": "https://kagi.com/search?q=",
}
DETECT_LANGUAGE = "auto"
_NEUTRAL_WORDS = ["Firefox", "Chrome", "YouTube"]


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
    beam_size: int = 1
    stream: str = "gpu"
    phrase_pause_ms: float = 320
    cpu_threads: int = 8
    gpu_runtime: str = "auto"
    gpu_lock: str = ""
    image: str = "localhost/skylark-whisper"
    models_dir: str = "~/.cache/skylark/models"
    cpu_python: str = "~/.local/share/skylark/venv/bin/python"

    prompt: str = ""
    vocabulary: list[str] = field(default_factory=list)
    hotwords: list[str] = field(default_factory=list)
    keep_clips: int = 0
    trailing_space: bool = True
    type_delay_ms: float = 0.8

    microphone: str = ""
    sounds: bool = True
    sound_volume: float = 0.25
    min_record_seconds: float = 0.35
    max_record_seconds: float = 120

    shortcut_dictate: str = ""
    shortcut_new: str = ""
    shortcut_continue: str = ""
    shortcut_hold: bool = True

    assistant_enabled: bool = True
    assistant_project: str = str(paths.ASSISTANT_PROJECT)
    assistant_provider: str = "claudeAgent"
    assistant_model: str = "claude-sonnet-5-6"
    assistant_options: list[str] = field(default_factory=lambda: ["effort=low"])
    assistant_prompt: str = ""
    assistant_vocabulary: list[str] = field(default_factory=list)
    assistant_confirm_seconds: float = 0
    assistant_new_key: str = "ctrl"
    assistant_continue_key: str = "shift"
    t3_cli: str = ""
    quick_commands: bool = True

    browser: str = "auto"
    browser_history: bool = True
    search_engine: str = "google"
    screen_share: bool = True
    hud: bool = True
    accessibility: bool = True
    desk_screens: list[str] = field(default_factory=list)

    tts_enabled: bool = True
    speak_replies: str = "needed"
    tts_voice: str = ""
    tts_speed: float = 1.0
    tts_volume: float = 0.6
    tts_python: str = "~/.local/share/skylark/tts/piper-venv/bin/python"
    tts_max_wait_minutes: float = 20

    places: dict[str, str] = field(default_factory=dict)

    @property
    def ui(self) -> str:
        return self.ui_language if self.ui_language in languages.available() else i18n.system_language()

    @property
    def spoken(self) -> str:
        return self.language or self.ui

    @property
    def user_language(self) -> str:
        return self.ui if self.spoken == DETECT_LANGUAGE else self.spoken

    @property
    def style(self) -> str:
        return self._own_or_default(self.prompt, "style")

    @property
    def command_style(self) -> str:
        return self._own_or_default(self.assistant_prompt, "command_style")

    @property
    def command_words(self) -> list[str]:
        words = languages.load(self.spoken, "dictation").get("command_words", _NEUTRAL_WORDS)
        return list(dict.fromkeys([*words, *self.assistant_vocabulary, *self.places]))

    @property
    def voice(self) -> str:
        return self.tts_voice or voices.default_for(self.user_language)

    @property
    def voice_path(self) -> Path:
        path = Path(self.voice).expanduser()
        return path if path.is_absolute() else paths.VOICES_DIR / f"{path.name.removesuffix('.onnx')}.onnx"

    @property
    def voice_language(self) -> str:
        return voices.language_of(self.voice_path.stem)

    @property
    def models_path(self) -> Path:
        return Path(self.models_dir).expanduser()

    def model_path(self, name: str) -> Path | None:
        own = Path(name).expanduser()
        if own.is_dir():
            return own
        folder = MODELS[name].cache_folder if name in MODELS else name
        snapshots = sorted((self.models_path / folder / "snapshots").glob("*/model.bin"))
        return snapshots[-1].parent if snapshots else None

    def in_effect(self) -> dict[str, Any]:
        derived = ("ui", "spoken", "user_language", "style", "command_style", "command_words", "voice_path")
        return {**self.__dict__, **{name: getattr(self, name) for name in derived}}

    def _own_or_default(self, own: str, key: str) -> str:
        defaults = {code: words[key] for code, words in languages.every("dictation").items()}
        return own if own and own not in defaults.values() else defaults.get(self.spoken, "")


@dataclass(frozen=True)
class Problem:
    text: str
    readable: bool

    def __str__(self) -> str:
        return self.text


def setting_names() -> list[str]:
    return [setting.name for setting in fields(Config)]


def load() -> tuple[Config, Problem | None]:
    try:
        stored = _read()
    except (OSError, tomllib.TOMLDecodeError) as error:
        i18n.use("auto")
        return Config(), Problem(f"{paths.CONFIG_FILE}: {error}", readable=False)
    known = {name: stored.pop(name) for name in setting_names() if name in stored}
    config = Config(**known)
    i18n.use(config.ui_language)
    if stored:
        return config, Problem(
            tr("unknown settings: {names}", names=", ".join(sorted(stored))), readable=True
        )
    return config, None


def write(name: str, value: Any) -> None:
    text = _toml({**_read(), name: value})
    tomllib.loads(text)
    _replace(paths.CONFIG_FILE.resolve(), text)


def _read() -> dict[str, Any]:
    if not paths.CONFIG_FILE.exists():
        return {}
    return tomllib.loads(paths.CONFIG_FILE.read_text(encoding="utf-8"))


def _toml(values: dict[str, Any]) -> str:
    plain = {name: value for name, value in values.items() if not isinstance(value, dict)}
    tables = {name: value for name, value in values.items() if isinstance(value, dict)}
    blocks = [_entries(plain), *(f"[{name}]\n{_entries(table)}" for name, table in tables.items())]
    return "\n".join(blocks)


def _entries(values: dict[str, Any]) -> str:
    return "".join(f"{_key(name)} = {toml_value(value)}\n" for name, value in values.items())


def _key(name: str) -> str:
    return name if name.isascii() and name.replace("_", "").isalnum() else _quoted(name)


def _quoted(text: str) -> str:
    return json.dumps(text, ensure_ascii=False).replace("\x7f", "\\u007f")


def toml_value(value: Any) -> str:
    match value:
        case bool():
            return "true" if value else "false"
        case str():
            return _quoted(value)
        case float():
            return f"{value:g}"
        case int():
            return str(value)
        case list() | tuple():
            return f"[{', '.join(toml_value(item) for item in value)}]"
        case dict():
            return "{" + ", ".join(f"{_key(name)} = {toml_value(item)}" for name, item in value.items()) + "}"
        case _:
            raise TypeError(f"{type(value).__name__} is not a setting")


def _replace(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    mode = path.stat().st_mode & 0o777 if path.exists() else 0o644
    with tempfile.NamedTemporaryFile(
        "w", encoding="utf-8", dir=path.parent, prefix=".config-", delete=False
    ) as draft:
        draft.write(text)
    Path(draft.name).chmod(mode)
    Path(draft.name).replace(path)
