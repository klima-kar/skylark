import shutil
import subprocess

from skylark import paths
from skylark.i18n import tr
from skylark.setup.console import detail, warn

_NAME = "skylark"
_SERVER = [str(paths.LAUNCHER), "mcp"]


def register_tools() -> None:
    if not shutil.which("claude"):
        warn(tr("There is no claude command: to use Claude, install it and run skylark install again."))
        return
    if " ".join(_SERVER) not in _described_server():
        _mcp("remove", "-s", "local", _NAME)
        _mcp("add", "-s", "local", _NAME, "--", *_SERVER)
    detail(tr("desktop tools in Claude Code: skylark"))


def unregister_tools() -> None:
    if shutil.which("claude"):
        _mcp("remove", "-s", "local", _NAME)


def _described_server() -> str:
    fields = dict(line.strip().split(": ", 1) for line in _mcp("get", _NAME).splitlines() if ": " in line)
    return f"{fields.get('Command', '')} {fields.get('Args', '')}"


def _mcp(*arguments: str) -> str:
    result = subprocess.run(
        ["claude", "mcp", *arguments], cwd=paths.REPOSITORY, capture_output=True, text=True
    )
    return result.stdout if result.returncode == 0 else ""
