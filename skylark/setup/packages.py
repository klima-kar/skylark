import shutil

from skylark.setup.check import output_of

FEDORA = (
    "python3-pyqt6",
    "python3-evdev",
    "python3-numpy",
    "python3-pillow",
    "python3-gobject",
    "at-spi2-core",
    "qt6-qtdeclarative",
    "layer-shell-qt",
    "pipewire-utils",
    "wl-clipboard",
    "libnotify",
)
_COMMANDS_FROM_ANY_SOURCE = ("uv",)


def missing() -> list[str]:
    packages = [name for name in FEDORA if output_of("rpm", "-q", "--whatprovides", name) is None]
    return [*packages, *(command for command in _COMMANDS_FROM_ANY_SOURCE if not shutil.which(command))]
