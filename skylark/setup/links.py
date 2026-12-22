import os
from pathlib import Path
from typing import NamedTuple

from skylark import paths
from skylark.i18n import tr
from skylark.setup.check import output_of
from skylark.setup.console import detail, heading, warn

_CONFIG = paths.CONFIG_DIR.parent
_SHARE = paths.DATA_DIR.parent
_COMMANDS = Path.home() / ".local/bin"
_ICONS_CHANGED = ("/KIconLoader", "org.kde.KIconLoader", "iconChanged", "i", "0")


class Link(NamedTuple):
    path: Path
    target: Path


COMMAND = Link(_COMMANDS / "skylark", paths.LAUNCHER)
LINKS = (
    COMMAND,
    Link(_CONFIG / "systemd/user/skylark.service", paths.REPOSITORY / "install/skylark.service"),
    Link(_SHARE / "applications/skylark.desktop", paths.REPOSITORY / "install/skylark.desktop"),
    Link(_SHARE / "icons/hicolor/scalable/apps/skylark.svg", paths.LOGO),
)


def create() -> None:
    heading(tr("Links"))
    for path, target in LINKS:
        path.parent.mkdir(parents=True, exist_ok=True)
        _keep_a_real_file(path)
        path.unlink(missing_ok=True)
        path.symlink_to(target)
        detail(f"{path} -> {target}")
    _show_the_new_icon_in_running_programs()
    if str(_COMMANDS) not in os.environ.get("PATH", "").split(":"):
        warn(
            tr("{folder} is not in this shell's PATH: use {command}", folder=_COMMANDS, command=COMMAND.path)
        )


def remove() -> None:
    heading(tr("Links"))
    for path, target in LINKS:
        if path.is_symlink() and path.resolve() == target.resolve():
            path.unlink()
            detail(tr("removed: {path}", path=path))


def _show_the_new_icon_in_running_programs() -> None:
    output_of("busctl", "--user", "emit", *_ICONS_CHANGED)


def _keep_a_real_file(path: Path) -> None:
    if path.is_symlink() or not path.exists():
        return
    kept = path.with_name(f"{path.name}.bak")
    path.replace(kept)
    warn(tr("{path} was there: kept as {kept}", path=path, kept=kept))
