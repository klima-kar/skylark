import subprocess
from pathlib import Path

from skylark import paths

NAME = "skylark-gpu"
IO_DIR = paths.RUNTIME_DIR / "io"

_MODELS_INSIDE = Path("/data/models")
_SINGLE_MODEL_INSIDE = Path("/data/model")
_WORKER_INSIDE = "/app/worker.py"
_ALLOCATOR_THAT_AVOIDS_GPU_RESETS = "CT2_CUDA_ALLOCATOR=cub_caching"
_NO_THREADS_SPINNING_BESIDE_THE_GPU = "OMP_NUM_THREADS=1"


def command(image: str, worker: Path, models: Path, model: Path) -> list[str]:
    if model.is_relative_to(models):
        model_inside, own_mount = _MODELS_INSIDE / model.relative_to(models), ()
    else:
        model_inside, own_mount = _SINGLE_MODEL_INSIDE, ("-v", f"{model}:{_SINGLE_MODEL_INSIDE}:ro")
    return [
        *("podman", "run", "--rm", "-i", "--name", NAME),
        *("--device", "/dev/kfd", "--device", "/dev/dri"),
        *("--security-opt", "seccomp=unconfined", "--security-opt", "label=disable", "--ipc", "host"),
        *("-e", _ALLOCATOR_THAT_AVOIDS_GPU_RESETS, "-e", _NO_THREADS_SPINNING_BESIDE_THE_GPU),
        *("-e", "PYTHONWARNINGS=ignore", "-e", "HF_HUB_OFFLINE=1"),
        *("-v", f"{models}:{_MODELS_INSIDE}:ro", *own_mount),
        *("-v", f"{IO_DIR}:{IO_DIR}", "-v", f"{worker}:{_WORKER_INSIDE}:ro"),
        *("--entrypoint", "python3", image, _WORKER_INSIDE, "--model", str(model_inside)),
    ]


def main_pid() -> int | None:
    inspect = ["podman", "inspect", "-f", "{{.State.Pid}}", NAME]
    try:
        answer = subprocess.run(inspect, capture_output=True, text=True, timeout=10).stdout.strip()
    except (OSError, subprocess.TimeoutExpired):
        return None
    return int(answer) if answer.isdigit() else None


def remove(grace_seconds: int) -> None:
    subprocess.run(
        ["podman", "rm", "-f", "-t", str(grace_seconds), NAME],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
