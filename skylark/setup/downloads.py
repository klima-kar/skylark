"""Downloads: Whisper models and Piper voices. ``skylark fetch`` and the settings window use it."""

from __future__ import annotations

import os
import subprocess
import urllib.request
from pathlib import Path

from skylark.config import Config
from skylark.paths import VOICES_DIR
from skylark.speech.models import MODELS
from skylark.i18n import tr

_PIPER = "https://huggingface.co/rhasspy/piper-voices/resolve/main"
# The first voice of a language is its default. name: (language, what the settings call it, address without .onnx)
VOICES = {
    "pl_PL-justyna_wg_glos-medium": ("pl", "Justyna", "https://huggingface.co/WitoldG/polish_piper_models/resolve/main/pl_PL-justyna_wg_glos-medium"),
    "pl_PL-gosia-medium": ("pl", "Gosia", f"{_PIPER}/pl/pl_PL/gosia/medium/pl_PL-gosia-medium"),
    "pl_PL-darkman-medium": ("pl", "Darkman", f"{_PIPER}/pl/pl_PL/darkman/medium/pl_PL-darkman-medium"),
    "pl_PL-mc_speech-medium": ("pl", "MC Speech", f"{_PIPER}/pl/pl_PL/mc_speech/medium/pl_PL-mc_speech-medium"),
    "en_US-lessac-medium": ("en", "Lessac (US)", f"{_PIPER}/en/en_US/lessac/medium/en_US-lessac-medium"),
    "en_GB-alba-medium": ("en", "Alba (GB)", f"{_PIPER}/en/en_GB/alba/medium/en_GB-alba-medium"),
    "de_DE-thorsten-medium": ("de", "Thorsten", f"{_PIPER}/de/de_DE/thorsten/medium/de_DE-thorsten-medium"),
    "uk_UA-ukrainian_tts-medium": ("uk", "Ukrainian TTS", f"{_PIPER}/uk/uk_UA/ukrainian_tts/medium/uk_UA-ukrainian_tts-medium"),
    "cs_CZ-jirka-medium": ("cs", "Jirka", f"{_PIPER}/cs/cs_CZ/jirka/medium/cs_CZ-jirka-medium"),
    "es_ES-davefx-medium": ("es", "Davefx", f"{_PIPER}/es/es_ES/davefx/medium/es_ES-davefx-medium"),
    "fr_FR-siwis-medium": ("fr", "Siwis", f"{_PIPER}/fr/fr_FR/siwis/medium/fr_FR-siwis-medium"),
}
MODEL_SIZE_GB = {"large-v3-turbo": 1.6, "large-v3": 3.1, "large-v2": 3.1}


def voice(name: str) -> Path:
    if name not in VOICES:
        raise ValueError(tr("unknown voice {name}; there are: {names}", name=name, names=", ".join(VOICES)))
    VOICES_DIR.mkdir(parents=True, exist_ok=True)
    for ext in ("onnx.json", "onnx"):  # the voice counts as installed once its .onnx is there
        dst = VOICES_DIR / f"{name}.{ext}"
        if dst.exists() and dst.stat().st_size:
            continue
        part = dst.with_name(dst.name + ".part")
        with urllib.request.urlopen(f"{VOICES[name][2]}.{ext}", timeout=30) as src, part.open("wb") as out:
            while chunk := src.read(1 << 20):
                out.write(chunk)
        os.replace(part, dst)
    return VOICES_DIR / f"{name}.onnx"


def whisper(cfg: Config, name: str) -> Path:
    if name not in MODEL_REPOS:
        raise ValueError(tr("unknown model {name}; there are: {names}", name=name, names=", ".join(MODEL_REPOS)))
    if have := cfg.model_path(name):
        return have
    python = Path(cfg.cpu_python).expanduser()
    if not python.exists():
        raise OSError(tr("Whisper's environment is missing ({path}): run ./install.sh", path=python))
    repo = MODEL_REPOS[name].removeprefix("models--").replace("--", "/", 1)
    r = subprocess.run([str(python), "-I", "-c", "import sys; from huggingface_hub import snapshot_download; "
                        "snapshot_download(sys.argv[1], cache_dir=sys.argv[2])", repo, str(cfg.models_path)],
                       stderr=subprocess.PIPE, text=True)
    if r.returncode or not (have := cfg.model_path(name)):
        raise OSError((r.stderr.strip().splitlines() or [tr("the download failed")])[-1])
    return have
