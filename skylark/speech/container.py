import os
import subprocess
import time
from pathlib import Path

from skylark import paths

NAME = "skylark-gpu"
IO_DIR = paths.RUNTIME_DIR / "io"

_MODELS_INSIDE = Path("/data/models")
_SINGLE_MODEL_INSIDE = Path("/data/model")
_WORKER_INSIDE = "/app/worker.py"
_ALLOCATOR_THAT_AVOIDS_GPU_RESETS = "CT2_CUDA_ALLOCATOR=cub_caching"
_NO_THREADS_SPINNING_BESIDE_THE_GPU = "OMP_NUM_THREADS=1"
_ROCM_DEVICE = Path("/dev/kfd")
_REMOVAL_SECONDS = 5
_SLICE_WITH_NORMAL_CPU_PRIORITY = "system.slice"


def command(image: str, worker: Path, models: Path, model: Path) -> list[str]:
    if model.is_relative_to(models):
        model_inside, own_mount = _MODELS_INSIDE / model.relative_to(models), ()
    else:
        model_inside, own_mount = _SINGLE_MODEL_INSIDE, ("-v", f"{model}:{_SINGLE_MODEL_INSIDE}:ro")
    return [
        *("docker", "run", "--rm", "-i", "--name", NAME, "--cgroup-parent", _SLICE_WITH_NORMAL_CPU_PRIORITY),
        *("--user", f"{os.getuid()}:{os.getgid()}", *_group_of_the_card()),
        *("-e", "HOME=/tmp", "--device", str(_ROCM_DEVICE), "--device", "/dev/dri"),
        *("--security-opt", "seccomp=unconfined", "--security-opt", "label=disable", "--ipc", "host"),
        *("-e", _ALLOCATOR_THAT_AVOIDS_GPU_RESETS, "-e", _NO_THREADS_SPINNING_BESIDE_THE_GPU),
        *("-e", "PYTHONWARNINGS=ignore", "-e", "HF_HUB_OFFLINE=1"),
        *("-v", f"{models}:{_MODELS_INSIDE}:ro", *own_mount),
        *("-v", f"{IO_DIR}:{IO_DIR}", "-v", f"{worker}:{_WORKER_INSIDE}:ro"),
        *("--entrypoint", "python3", image, _WORKER_INSIDE, "--model", str(model_inside)),
    ]


def main_pid() -> int | None:
    inspect = ["docker", "inspect", "-f", "{{.State.Pid}}", NAME]
    try:
        answer = subprocess.run(inspect, capture_output=True, text=True, timeout=10).stdout.strip()
    except (OSError, subprocess.TimeoutExpired):
        return None
    return int(answer) if answer.isdigit() else None


def remove(grace_seconds: int) -> None:
    _succeeds("docker", "stop", "-t", str(grace_seconds), NAME)
    _succeeds("docker", "rm", "-f", NAME)
    _wait_until_the_name_is_free()


def _wait_until_the_name_is_free() -> None:
    deadline = time.monotonic() + _REMOVAL_SECONDS
    while _succeeds("docker", "inspect", NAME) and time.monotonic() < deadline:
        time.sleep(0.1)


def _group_of_the_card() -> list[str]:
    return ["--group-add", str(_ROCM_DEVICE.stat().st_gid)] if _ROCM_DEVICE.exists() else []


def _succeeds(*command: str) -> bool:
    silent = subprocess.DEVNULL
    return subprocess.run(command, stdout=silent, stderr=silent).returncode == 0
