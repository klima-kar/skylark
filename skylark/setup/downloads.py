import subprocess
import urllib.request
from pathlib import Path

from skylark.config import Config
from skylark.i18n import tr
from skylark.paths import VOICES_DIR
from skylark.speech.models import MODELS
from skylark.voice.voices import VOICES

_VOICE_FILES_WITH_THE_PROOF_OF_INSTALLATION_LAST = (".onnx.json", ".onnx")
_CHUNK_BYTES = 1 << 20
_DOWNLOAD_SNAPSHOT = """
import sys
from huggingface_hub import snapshot_download
repository, folder = sys.argv[1:]
snapshot_download(repository, cache_dir=folder)
"""


def voice(name: str) -> Path:
    if name not in VOICES:
        raise ValueError(tr("unknown voice {name}; there are: {names}", name=name, names=", ".join(VOICES)))
    VOICES_DIR.mkdir(parents=True, exist_ok=True)
    for suffix in _VOICE_FILES_WITH_THE_PROOF_OF_INSTALLATION_LAST:
        _download(VOICES[name].address(name) + suffix, VOICES_DIR / f"{name}{suffix}")
    return VOICES_DIR / f"{name}.onnx"


def whisper(config: Config, name: str) -> Path:
    if name not in MODELS:
        raise ValueError(tr("unknown model {name}; there are: {names}", name=name, names=", ".join(MODELS)))
    if installed := config.model_path(name):
        return installed
    python = Path(config.cpu_python).expanduser()
    if not python.exists():
        raise OSError(tr("Whisper's environment is missing ({path}): run skylark install", path=python))
    errors = _run_in(python, _DOWNLOAD_SNAPSHOT, MODELS[name].repository, str(config.models_path))
    installed = config.model_path(name)
    if errors is not None or installed is None:
        raise OSError(errors or tr("the download failed"))
    return installed


def _download(address: str, path: Path) -> None:
    if path.exists() and path.stat().st_size:
        return
    unfinished = path.with_name(f"{path.name}.part")
    with urllib.request.urlopen(address, timeout=30) as source, unfinished.open("wb") as target:
        while chunk := source.read(_CHUNK_BYTES):
            target.write(chunk)
    unfinished.replace(path)


def _run_in(python: Path, code: str, *arguments: str) -> str | None:
    result = subprocess.run([str(python), "-I", "-c", code, *arguments], stderr=subprocess.PIPE, text=True)
    if result.returncode == 0:
        return None
    return (result.stderr.strip().splitlines() or [""])[-1]
