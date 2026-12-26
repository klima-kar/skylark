from collections.abc import Iterator
from pathlib import Path

from skylark.config import Config
from skylark.i18n import tr
from skylark.setup.check import Check, judge
from skylark.speech import gpu


def whisper(config: Config) -> Iterator[Check]:
    python = Path(config.cpu_python).expanduser()
    yield judge(
        "core",
        tr("Whisper on the processor"),
        python.exists(),
        problem=tr("Missing: {names}", names=python),
        fix="skylark install",
    )
    yield judge(
        "core",
        tr("Model {name}", name=config.cpu_model),
        config.model_path(config.cpu_model) is not None,
        problem=tr("It is not in {folder}", folder=config.models_dir),
        fix=f"skylark fetch whisper {config.cpu_model}",
    )
    if config.mode != "cpu":
        yield from _graphics_card(config, python)


def voice(config: Config) -> Iterator[Check]:
    if not config.tts_enabled:
        return
    name = config.voice_path.stem
    title = tr("The assistant's voice")
    if not Path(config.tts_python).expanduser().exists():
        yield Check(
            "assistant",
            title,
            "warn",
            tr("Piper is missing: the assistant will only write."),
            "skylark install",
        )
        return
    yield judge(
        "assistant",
        title,
        config.voice_path.exists(),
        detail=name,
        problem=tr("The voice {name} is missing.", name=name),
        fix=f"skylark fetch voice {name}",
        otherwise="warn",
    )


def _graphics_card(config: Config, python: Path) -> Iterator[Check]:
    title = tr("Whisper on the graphics card")
    runtime = gpu.runtime(config.gpu_runtime)
    if runtime is None:
        problem = tr("No AMD card with ROCm and no NVIDIA card: the processor does it (~4 s a sentence).")
        yield Check("gpu", title, "warn", problem)
        return
    if runtime == "docker":
        ready, needed = gpu.image_exists(config.image), tr("the image {image}", image=config.image)
        if not ready and not gpu.docker_answers():
            needed = tr("access to Docker (skylark install --system, then log in again)")
    else:
        ready, needed = gpu.cuda_env(python) is not None, tr("the CUDA libraries")
    memory = gpu.vram_gb()
    card = f"{memory.total:.0f} GB VRAM" if memory else ""
    yield judge(
        "gpu",
        title,
        ready,
        detail=card,
        problem=tr(
            "There is a card ({card}), but it lacks {what}: the processor does it.",
            card=card or "NVIDIA",
            what=needed,
        ),
        fix="skylark install --gpu",
        otherwise="warn",
    )
    if ready:
        yield from _graphics_models(config)


def _graphics_models(config: Config) -> Iterator[Check]:
    for name in dict.fromkeys([config.gpu_model, config.gpu_fallback_model]):
        if name and config.model_path(name) is None:
            title = tr("Model {name}", name=name)
            yield Check("gpu", title, "warn", tr("Not downloaded."), f"skylark fetch whisper {name}")
