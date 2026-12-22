"""Is the GPU free for dictation? VRAM, other ROCm (KFD) processes, a shared GPU lock file.

Two ways to run on a GPU: AMD in a podman container (docker/whisper), NVIDIA in the CPU's own venv,
whose CTranslate2 wheel knows CUDA (it needs the cuBLAS and cuDNN wheels: ``install.sh --gpu``).

Never run GPU work alongside other GPU work: dictation loads on the GPU only
when no other compute process holds /dev/kfd and the lock file (``gpu_lock``) is free, and it leaves the
GPU as soon as one shows up. Games don't use KFD; for them the VRAM check is what counts.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path

from skylark.i18n import tr

KFD_PROCS = Path("/sys/class/kfd/kfd/proc")


def _drm_card() -> Path | None:
    for card in sorted(Path("/sys/class/drm").glob("card[0-9]*")):
        dev = card / "device"
        if (dev / "mem_info_vram_total").exists():
            return dev
    return None


CARD = _drm_card()


def runtime(wanted: str = "auto") -> str | None:
    """How to reach the GPU here: "podman" (AMD), "venv" (NVIDIA) or None."""
    if wanted in ("podman", "venv"):
        return wanted
    if Path("/dev/kfd").exists():
        return "podman"
    return "venv" if shutil.which("nvidia-smi") else None


def cuda_env(python: Path) -> dict[str, str] | None:
    """The environment in which the venv's CTranslate2 finds NVIDIA's libraries; None = not installed."""
    libs = [str(p) for p in python.parent.parent.glob("lib*/python3*/site-packages/nvidia/*/lib") if p.is_dir()]
    if not any("cublas" in p for p in libs):
        return None
    return {**os.environ, "LD_LIBRARY_PATH": ":".join([*libs, *filter(None, [os.environ.get("LD_LIBRARY_PATH")])])}


def _nvidia_vram() -> tuple[float, float] | None:
    try:
        out = subprocess.run(["nvidia-smi", "--query-gpu=memory.used,memory.total", "--format=csv,noheader,nounits"],
                             capture_output=True, text=True, timeout=5).stdout
        used, total = (float(x) for x in out.splitlines()[0].split(","))
    except (OSError, ValueError, IndexError, subprocess.TimeoutExpired):
        return None
    return used / 1024, total / 1024


def vram_gb() -> tuple[float, float] | None:
    """(used, total) VRAM in GB, or None when no card tells."""
    if not Path("/dev/kfd").exists() and shutil.which("nvidia-smi"):
        return _nvidia_vram()
    if CARD is None:
        return None
    try:
        used = int((CARD / "mem_info_vram_used").read_text())
        total = int((CARD / "mem_info_vram_total").read_text())
    except (OSError, ValueError):
        return None
    return used / 2**30, total / 2**30


def kfd_pids() -> set[int]:
    """PIDs of the processes that hold the ROCm compute device."""
    try:
        return {int(p.name) for p in KFD_PROCS.iterdir() if p.name.isdigit()}
    except OSError:
        return set()


def process_name(pid: int) -> str:
    try:
        cmd = Path(f"/proc/{pid}/cmdline").read_bytes().split(b"\0")
        return " ".join(c.decode(errors="replace") for c in cmd[:3] if c)[:80] or f"pid {pid}"
    except OSError:
        return f"pid {pid}"


def lock_held(path: Path) -> bool:
    """Someone holds a flock on ``path`` (read from /proc/locks: testing it would take it)."""
    if path == Path():  # gpu_lock = ""
        return False
    try:
        st = path.stat()
    except OSError:
        return False
    # WHY: on btrfs stat's st_dev (a subvolume's) differs from the one /proc/locks prints: match the inode.
    suffix = f":{st.st_ino}"
    try:
        for line in Path("/proc/locks").read_text().splitlines():
            parts = line.split()
            if "FLOCK" in parts and any(x.endswith(suffix) and x.count(":") == 2 for x in parts):
                return True
    except OSError:
        pass
    return False


_image_cache: dict[str, tuple[float, bool]] = {}


def image_exists(image: str) -> bool:
    """``podman image exists``, remembered for 5 minutes (it is on the press path)."""
    hit = _image_cache.get(image)
    if hit and time.monotonic() - hit[0] < 300:
        return hit[1]
    try:
        ok = subprocess.run(["podman", "image", "exists", image], timeout=10).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        ok = False
    _image_cache[image] = (time.monotonic(), ok)
    return ok


@dataclass
class Verdict:
    ok: bool
    reason: str


def check(need_gb: float, reserve_gb: float, lock: Path, own_pids: set[int] = frozenset()) -> Verdict:
    """May dictation load a model of ``need_gb`` on the GPU now?"""
    foreign = kfd_pids() - set(own_pids)
    if foreign:
        names = ", ".join(process_name(p) for p in sorted(foreign))
        return Verdict(False, tr("the GPU is busy with something else ({names})", names=names))
    if lock_held(lock):
        return Verdict(False, tr("another GPU job is running (gpu_lock)"))
    v = vram_gb()
    if v is not None:
        used, total = v
        free = total - used
        if free < need_gb + reserve_gb:
            return Verdict(False, tr("too little free VRAM ({free:.1f} of {total:.0f} GB)", free=free, total=total))
    return Verdict(True, tr("the GPU is free"))
