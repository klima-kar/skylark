"""T3 Code as the daemon and the settings see it: its command line, and which agents and models it has."""

from __future__ import annotations

import json
import os
import shutil
from pathlib import Path

from skylark.config import Config
from skylark.paths import RUNTIME_DIR
from skylark.i18n import tr

# These carry the hooks (assistant/.claude/settings.json) that stop and correct a turn at any step.
HOOKED = {"claudeAgent"}


def home() -> Path:
    return Path(os.environ.get("T3CODE_HOME") or Path.home() / ".t3")


def cli(cfg: Config) -> str | None:
    """The t3 command: the one set in config.toml, else the installed one."""
    for path in (cfg.t3_cli, "~/.local/bin/t3", str(home() / "bin/t3")):
        if path and os.access(Path(path).expanduser(), os.X_OK):
            return str(Path(path).expanduser())
    return shutil.which("t3")


def command(cfg: Config) -> tuple[list[str], dict[str, str]]:
    """The command line's beginning and its environment. WHY: the AppImage's ``t3`` mounts it on every
    call (~0.35 s); while the desktop app runs, its mount already has the CLI: run that directly."""
    env = dict(os.environ)
    for mount in sorted(Path("/tmp").glob(".mount_T3-Cod*")):
        exe, entry = mount / "t3code", mount / "resources/app.asar/apps/server/dist/bin.mjs"
        if exe.exists() and os.access(exe, os.X_OK):
            cache = RUNTIME_DIR / "node-cache"
            cache.mkdir(parents=True, exist_ok=True)
            env |= {"ELECTRON_RUN_AS_NODE": "1", "NODE_COMPILE_CACHE": str(cache),
                    "T3CODE_HOME": str(home()), "T3CODE_CLI_PATH": str(home() / "bin/t3")}
            return [str(exe), str(entry)], env
    found = cli(cfg)
    if not found:
        raise OSError(tr("T3 Code (the t3 command) was not found"))
    return [found], env


def _options(model: dict) -> list[dict]:
    out = []
    for d in (model.get("capabilities") or {}).get("optionDescriptors") or []:
        if d.get("type") == "boolean":
            choices = [{"id": "false", "label": tr("No")}, {"id": "true", "label": tr("Yes")}]
            default = "true" if d.get("currentValue") is True else "false"
        else:
            choices = [{"id": str(o.get("id")), "label": str(o.get("label") or o.get("id"))} for o in d.get("options") or []]
            default = str(d.get("currentValue") or next((o["id"] for o in d.get("options") or [] if o.get("isDefault")), ""))
        if len(choices) > 1:
            out.append({"id": str(d.get("id")), "label": str(d.get("label") or d.get("id")), "choices": choices, "default": default})
    return out


def providers() -> list[dict]:
    """The agents switched on in T3 Code with their models and options, from the lists T3 keeps for
    itself. It has no command for that; when the files change shape, the settings take typed names."""
    found = []
    for path in sorted((home() / "caches").glob("*.json")):
        try:
            d = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(d, dict) or not isinstance(d.get("models"), list) or not d.get("enabled") or not d.get("instanceId"):
            continue
        models = [{"id": str(m["slug"]), "label": str(m.get("name") or m["slug"]), "options": _options(m),
                   "default": bool(m.get("isDefault"))}
                  for m in d["models"] if isinstance(m, dict) and m.get("slug")]
        if models:
            found.append({"id": str(d["instanceId"]), "label": str(d.get("displayName") or d["instanceId"]),
                          "ready": d.get("status") == "ready", "hooks": str(d.get("driver")) in HOOKED, "models": models})
    return sorted(found, key=lambda p: (not p["hooks"], p["label"].lower()))
