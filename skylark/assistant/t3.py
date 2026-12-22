import json
import os
import shutil
from pathlib import Path
from typing import Any, TypedDict

from skylark.config import Config
from skylark.i18n import tr
from skylark.paths import RUNTIME_DIR

HOOKED = {"claudeAgent"}
APPIMAGE_MOUNTS = Path("/tmp")


class Choice(TypedDict):
    id: str
    label: str


class Option(TypedDict):
    id: str
    label: str
    choices: list[Choice]
    default: str


class Model(TypedDict):
    id: str
    label: str
    options: list[Option]
    default: bool


class Provider(TypedDict):
    id: str
    label: str
    ready: bool
    hooks: bool
    models: list[Model]


def home() -> Path:
    return Path(os.environ.get("T3CODE_HOME") or Path.home() / ".t3")


def cli(config: Config) -> str | None:
    for candidate in (config.t3_cli, "~/.local/bin/t3", str(home() / "bin/t3")):
        path = Path(candidate).expanduser()
        if candidate and os.access(path, os.X_OK):
            return str(path)
    return shutil.which("t3")


def command(config: Config) -> tuple[list[str], dict[str, str]]:
    if from_running_app := _command_without_mounting_the_appimage():
        return from_running_app
    found = cli(config)
    if not found:
        raise OSError(tr("T3 Code (the t3 command) was not found"))
    return [found], dict(os.environ)


def providers() -> list[Provider]:
    caches = (_json(path) for path in sorted((home() / "caches").glob("*.json")))
    found = [_provider(cache) for cache in caches if _describes_a_provider(cache)]
    usable = [provider for provider in found if provider["models"]]
    return sorted(usable, key=lambda provider: (not provider["hooks"], provider["label"].lower()))


def _command_without_mounting_the_appimage() -> tuple[list[str], dict[str, str]] | None:
    for mount in sorted(APPIMAGE_MOUNTS.glob(".mount_T3-Cod*")):
        executable = mount / "t3code"
        if executable.exists() and os.access(executable, os.X_OK):
            entry = mount / "resources/app.asar/apps/server/dist/bin.mjs"
            return [str(executable), str(entry)], os.environ | _node_environment()
    return None


def _node_environment() -> dict[str, str]:
    cache = RUNTIME_DIR / "node-cache"
    cache.mkdir(parents=True, exist_ok=True)
    return {
        "ELECTRON_RUN_AS_NODE": "1",
        "NODE_COMPILE_CACHE": str(cache),
        "T3CODE_HOME": str(home()),
        "T3CODE_CLI_PATH": str(home() / "bin/t3"),
    }


def _json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _describes_a_provider(cache: Any) -> bool:
    return (
        isinstance(cache, dict)
        and isinstance(cache.get("models"), list)
        and bool(cache.get("enabled"))
        and bool(cache.get("instanceId"))
    )


def _provider(cache: dict[str, Any]) -> Provider:
    return Provider(
        id=str(cache["instanceId"]),
        label=str(cache.get("displayName") or cache["instanceId"]),
        ready=cache.get("status") == "ready",
        hooks=str(cache.get("driver")) in HOOKED,
        models=[_model(model) for model in cache["models"] if isinstance(model, dict) and model.get("slug")],
    )


def _model(model: dict[str, Any]) -> Model:
    descriptors = (model.get("capabilities") or {}).get("optionDescriptors") or []
    options = [_option(descriptor) for descriptor in descriptors]
    return Model(
        id=str(model["slug"]),
        label=str(model.get("name") or model["slug"]),
        options=[option for option in options if len(option["choices"]) > 1],
        default=bool(model.get("isDefault")),
    )


def _option(descriptor: dict[str, Any]) -> Option:
    is_switch = descriptor.get("type") == "boolean"
    choices, default = _switch(descriptor) if is_switch else _selection(descriptor)
    return Option(
        id=str(descriptor.get("id")),
        label=str(descriptor.get("label") or descriptor.get("id")),
        choices=choices,
        default=default,
    )


def _switch(descriptor: dict[str, Any]) -> tuple[list[Choice], str]:
    choices = [Choice(id="false", label=tr("No")), Choice(id="true", label=tr("Yes"))]
    return choices, "true" if descriptor.get("currentValue") is True else "false"


def _selection(descriptor: dict[str, Any]) -> tuple[list[Choice], str]:
    options = descriptor.get("options") or []
    choices = [
        Choice(id=str(item.get("id")), label=str(item.get("label") or item.get("id"))) for item in options
    ]
    preset = next((item["id"] for item in options if item.get("isDefault")), "")
    return choices, str(descriptor.get("currentValue") or preset)
