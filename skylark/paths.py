import os
from pathlib import Path


def _base(variable: str, default: Path) -> Path:
    return Path(os.environ.get(variable) or default) / "skylark"


PACKAGE = Path(__file__).parent
REPOSITORY = PACKAGE.parent
ASSISTANT_PROJECT = REPOSITORY / "assistant"
LAUNCHER = REPOSITORY / "bin/skylark"
LOGO = REPOSITORY / "assets/logo.svg"

CONFIG_DIR = _base("XDG_CONFIG_HOME", Path.home() / ".config")
CONFIG_FILE = CONFIG_DIR / "config.toml"
ROUTINES_FILE = CONFIG_DIR / "routines.json"

STATE_DIR = _base("XDG_STATE_HOME", Path.home() / ".local/state")
HISTORY_FILE = STATE_DIR / "history.jsonl"
CLIPS_DIR = STATE_DIR / "clips"
LOG_FILE = STATE_DIR / "skylark.log"

DATA_DIR = _base("XDG_DATA_HOME", Path.home() / ".local/share")
VOICES_DIR = DATA_DIR / "tts/piper-voices"

RUNTIME_DIR = _base("XDG_RUNTIME_DIR", Path(f"/run/user/{os.getuid()}"))
SOCKET = RUNTIME_DIR / "skylark.sock"
