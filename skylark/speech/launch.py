from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

from skylark import languages
from skylark.config import Config
from skylark.speech import container, gpu

_WORKER = Path(__file__).with_name("whisper_worker.py")


class Device(StrEnum):
    GPU = "gpu"
    CPU = "cpu"


@dataclass(frozen=True)
class Launch:
    device: Device
    model: str
    command: list[str]
    environment: dict[str, str] | None = None
    in_container: bool = False


def on_gpu(config: Config, name: str) -> Launch | None:
    model = config.model_path(name)
    if model is None:
        return None
    options = ["--device", "cuda", "--compute", "float16", *_transcription_options(config)]
    if gpu.runtime(config.gpu_runtime) == "venv":
        python = Path(config.cpu_python).expanduser()
        command = [*_in_venv(python, model), *options]
        return Launch(Device.GPU, name, command, environment=gpu.cuda_env(python))
    command = [*container.command(config.image, _WORKER, config.models_path, model), *options]
    return Launch(Device.GPU, name, command, in_container=True)


def on_cpu(config: Config) -> Launch | None:
    model = config.model_path(config.cpu_model)
    python = Path(config.cpu_python).expanduser()
    if model is None or not python.exists():
        return None
    options = ["--device", "cpu", "--compute", "int8", "--threads", str(config.cpu_threads)]
    command = [*_in_venv(python, model), *options, *_transcription_options(config)]
    return Launch(Device.CPU, config.cpu_model, command)


def _in_venv(python: Path, model: Path) -> list[str]:
    return [str(python), "-I", str(_WORKER), "--model", str(model)]


def _transcription_options(config: Config) -> list[str]:
    return [
        *("--language", config.spoken, "--beam-size", str(config.beam_size)),
        *("--prompt", config.style, "--assistant-prompt", config.command_style),
        *("--hotwords", *config.hotwords),
        *("--vocabulary", *config.vocabulary),
        *("--assistant-vocabulary", *config.command_words),
        *("--hallucinations", *_hallucinations()),
    ]


def _hallucinations() -> list[str]:
    return [phrase for words in languages.every("speech").values() for phrase in words["hallucinations"]]
