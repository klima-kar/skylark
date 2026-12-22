import functools
import json
import tomllib
from pathlib import Path

ROOT = Path(__file__).parent
SOURCE = "en"


@functools.cache
def available() -> dict[str, str]:
    codes = sorted(path.parent.name for path in ROOT.glob("*/about.toml"))
    return {code: load(code, "about")["name"] for code in sorted(codes, key=lambda code: code != SOURCE)}


@functools.cache
def load(language: str, name: str) -> dict:
    path = ROOT / language / f"{name}.toml"
    return tomllib.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def every(name: str) -> dict[str, dict]:
    return {code: load(code, name) for code in available()}


@functools.cache
def messages(language: str) -> dict[str, str]:
    path = ROOT / language / "messages.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
