import getpass
import os
import shutil
import subprocess
import sys
from pathlib import Path

from skylark import paths
from skylark.i18n import tr
from skylark.setup import packages
from skylark.setup.console import detail, heading, warn
from skylark.speech import gpu

_VIRTUAL_INPUT = Path("/dev/uinput")
_AMD_COMPUTE = Path("/dev/kfd")
_ALLOW_DOCKER = 'systemctl enable --now docker.service && usermod -aG docker "$1"'
_ALLOW_VIRTUAL_INPUT = """
install -m644 "$1" /etc/udev/rules.d/60-skylark.rules
echo uinput > /etc/modules-load.d/skylark.conf
modprobe uinput
udevadm control --reload
udevadm trigger --action=change /dev/uinput
udevadm settle
"""


def prepare() -> None:
    _install_packages()
    if _AMD_COMPUTE.exists() and shutil.which("docker"):
        _allow_docker()
    _allow_typing_and_clicking()


def _install_packages() -> None:
    heading(tr("System packages"))
    missing = packages.missing()
    if _AMD_COMPUTE.exists() and not shutil.which("docker"):
        missing.append("moby-engine")
    if not missing:
        detail(tr("complete"))
    elif shutil.which("dnf"):
        _as_root("dnf", "install", "-y", *missing)
    else:
        warn(tr("This is not Fedora. Install the counterparts of: {names}", names=", ".join(missing)))


def _allow_docker() -> None:
    heading(tr("Whisper on the graphics card"))
    if gpu.docker_answers():
        detail(tr("granted"))
        return
    _as_root("sh", "-ec", _ALLOW_DOCKER, "sh", getpass.getuser())
    warn(tr("it starts working after the next login"))


def _allow_typing_and_clicking() -> None:
    heading(tr("Access to /dev/uinput (typing and clicking)"))
    if not _may_type():
        rule = paths.REPOSITORY / "install/60-skylark.rules"
        _as_root("sh", "-ec", _ALLOW_VIRTUAL_INPUT, "sh", str(rule))
    if _may_type():
        detail(tr("granted"))
    else:
        warn(tr("it starts working after the next login"))


def _may_type() -> bool:
    return os.access(_VIRTUAL_INPUT, os.W_OK)


def _as_root(*command: str) -> None:
    subprocess.run([*_elevation(), *command], check=True)


def _elevation() -> list[str]:
    if os.getuid() == 0:
        return []
    needs_no_password = subprocess.run(["sudo", "-n", "true"], capture_output=True).returncode == 0
    return ["sudo"] if needs_no_password or sys.stdin.isatty() else ["pkexec"]
