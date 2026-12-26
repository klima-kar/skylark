import functools
import os
import shutil
import subprocess
import time
from pathlib import Path
from typing import NamedTuple

from skylark.i18n import tr

_ROCM_DEVICE = Path("/dev/kfd")
_ROCM_PROCESSES = Path("/sys/class/kfd/kfd/proc")
_GRAPHICS_CARDS = Path("/sys/class/drm")
_LOCK_TABLE = Path("/proc/locks")
_NO_LOCK = Path()
_IMAGE_REMEMBERED_SECONDS = 300
_image_checks: dict[str, tuple[float, bool]] = {}


class Memory(NamedTuple):
    used: float
    total: float

    @property
    def free(self) -> float:
        return self.total - self.used


def runtime(wanted: str = "auto") -> str | None:
    if wanted in ("docker", "venv"):
        return wanted
    if _ROCM_DEVICE.exists():
        return "docker"
    return "venv" if shutil.which("nvidia-smi") else None


def obstacle(needed_gb: float, reserve_gb: float, lock: Path, own_pids: set[int]) -> str | None:
    if others := rocm_pids() - own_pids:
        return tr("the GPU is busy with something else ({names})", names=process_names(others))
    if lock_held(lock):
        return tr("another GPU job is running (gpu_lock)")
    memory = vram_gb()
    if memory and memory.free < needed_gb + reserve_gb:
        return tr("too little free VRAM ({free:.1f} of {total:.0f} GB)", free=memory.free, total=memory.total)
    return None


def vram_gb() -> Memory | None:
    if not _ROCM_DEVICE.exists() and shutil.which("nvidia-smi"):
        return _nvidia_memory()
    return _amd_memory()


def cuda_env(python: Path) -> dict[str, str] | None:
    packages = python.parent.parent.glob("lib*/python3*/site-packages/nvidia/*/lib")
    libraries = [str(path) for path in packages if path.is_dir()]
    if not any("cublas" in path for path in libraries):
        return None
    inherited = os.environ.get("LD_LIBRARY_PATH")
    return {**os.environ, "LD_LIBRARY_PATH": ":".join([*libraries, *([inherited] if inherited else [])])}


def image_exists(image: str) -> bool:
    checked_at, exists = _image_checks.get(image, (0.0, False))
    if image in _image_checks and time.monotonic() - checked_at < _IMAGE_REMEMBERED_SECONDS:
        return exists
    exists = _docker_succeeds("image", "inspect", "-f", "{{.Id}}", image)
    _image_checks[image] = (time.monotonic(), exists)
    return exists


def docker_answers() -> bool:
    return _docker_succeeds("version")


def _docker_succeeds(*arguments: str) -> bool:
    try:
        return subprocess.run(["docker", *arguments], capture_output=True, timeout=10).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def rocm_pids() -> set[int]:
    try:
        return {int(process.name) for process in _ROCM_PROCESSES.iterdir() if process.name.isdigit()}
    except OSError:
        return set()


def process_names(pids: set[int]) -> str:
    return ", ".join(_process_name(pid) for pid in sorted(pids))


def lock_held(path: Path) -> bool:
    if path == _NO_LOCK:
        return False
    try:
        inode = path.stat().st_ino
        locks = _LOCK_TABLE.read_text().splitlines()
    except OSError:
        return False
    return any(_is_flock_on_inode(lock.split(), inode) for lock in locks)


def _is_flock_on_inode(lock: list[str], inode: int) -> bool:
    return "FLOCK" in lock and any(field.count(":") == 2 and field.endswith(f":{inode}") for field in lock)


def _process_name(pid: int) -> str:
    unnamed = f"pid {pid}"
    try:
        arguments = Path(f"/proc/{pid}/cmdline").read_bytes().split(b"\0")
    except OSError:
        return unnamed
    return (
        " ".join(argument.decode(errors="replace") for argument in arguments[:3] if argument)[:80] or unnamed
    )


def _nvidia_memory() -> Memory | None:
    query = ["nvidia-smi", "--query-gpu=memory.used,memory.total", "--format=csv,noheader,nounits"]
    try:
        answer = subprocess.run(query, capture_output=True, text=True, timeout=5).stdout
        used, total = (float(megabytes) / 1024 for megabytes in answer.splitlines()[0].split(","))
    except (OSError, ValueError, IndexError, subprocess.TimeoutExpired):
        return None
    return Memory(used, total)


def _amd_memory() -> Memory | None:
    card = _amd_card()
    if card is None:
        return None
    try:
        used, total = (
            int((card / f"mem_info_vram_{what}").read_text()) / 2**30 for what in ("used", "total")
        )
    except (OSError, ValueError):
        return None
    return Memory(used, total)


@functools.cache
def _amd_card() -> Path | None:
    devices = (card / "device" for card in sorted(_GRAPHICS_CARDS.glob("card[0-9]*")))
    return next((device for device in devices if (device / "mem_info_vram_total").exists()), None)
