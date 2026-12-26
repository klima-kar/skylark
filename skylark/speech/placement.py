from pathlib import Path

from skylark.config import Config
from skylark.i18n import tr
from skylark.speech import games, gpu
from skylark.speech.models import MODELS

_UNKNOWN_MODEL_VRAM_GB = 5.4
_VRAM_A_STARTING_GAME_LEAVES_GB = 0.4


class GpuUnavailableError(Exception):
    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


def model_for_gpu(config: Config, own_pids: set[int]) -> str:
    if config.mode == "cpu":
        raise GpuUnavailableError(tr("mode: CPU only"))
    if missing := _missing_for_gpu(config):
        raise GpuUnavailableError(missing)
    obstacles = []
    for name in filter(None, (config.gpu_model, config.gpu_fallback_model)):
        obstacle = _obstacle(config, name, own_pids)
        if obstacle is None:
            return name
        obstacles.append(obstacle)
    raise GpuUnavailableError(obstacles[0] if obstacles else tr("no model for the GPU"))


def reason_to_leave_gpu(config: Config, own_pids: set[int], loaded: bool) -> str | None:
    if config.mode == "gpu":
        return None
    if games.steam_runs_a_game():
        return tr("left the GPU to a game")
    others = gpu.rocm_pids() - own_pids
    if loaded and others:
        return tr("left the GPU to: {names}", names=gpu.process_names(others))
    if gpu.lock_held(_lock(config)):
        return tr("left the GPU to another job (gpu_lock)")
    memory = gpu.vram_gb()
    if memory and memory.free < _VRAM_A_STARTING_GAME_LEAVES_GB:
        return tr("left the GPU: little VRAM ({free:.1f} GB free)", free=memory.free)
    return None


def _missing_for_gpu(config: Config) -> str | None:
    match gpu.runtime(config.gpu_runtime):
        case None:
            return tr("no supported graphics card (AMD with ROCm, or NVIDIA)")
        case "docker" if not gpu.image_exists(config.image):
            if not gpu.docker_answers():
                return tr("no access to Docker (skylark install --system, then log in again)")
            return tr("the image {image} is missing (skylark install --gpu)", image=config.image)
        case "venv" if gpu.cuda_env(Path(config.cpu_python).expanduser()) is None:
            return tr("Whisper's environment lacks the CUDA libraries (skylark install --gpu)")
    return None


def _obstacle(config: Config, name: str, own_pids: set[int]) -> str | None:
    if config.model_path(name) is None:
        return tr("the model {name} is not in {folder}", name=name, folder=config.models_dir)
    if config.mode == "gpu":
        return None
    if games.steam_runs_a_game():
        return tr("a game is running")
    needed = MODELS[name].vram_gb if name in MODELS else _UNKNOWN_MODEL_VRAM_GB
    return gpu.obstacle(needed, config.gpu_reserve_gb, _lock(config), own_pids)


def _lock(config: Config) -> Path:
    return Path(config.gpu_lock).expanduser()
