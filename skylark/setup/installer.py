import shutil
import subprocess
import time
from pathlib import Path

from skylark import config, paths
from skylark.assistant import t3
from skylark.config import Config
from skylark.i18n import tr
from skylark.setup import claude_code, doctor, downloads, links
from skylark.setup.console import detail, heading, warn
from skylark.speech import gpu
from skylark.voice.voices import VOICES

SERVICE = "skylark.service"
_PYTHON_WITH_ALL_WHEELS = "3.12"
_REQUIREMENTS = paths.REPOSITORY / "install"
_SECONDS_TO_START = 5
_T3_SECONDS = 30


class MissingTool(Exception):
    pass


def install(with_gpu: bool) -> int:
    if not shutil.which("uv"):
        raise MissingTool(tr("uv is missing, maybe with other packages: first skylark install --system"))
    settings, _ = config.load()
    links.create()
    _create_notes_about_the_user()
    _install_whisper(settings)
    if settings.tts_enabled:
        _install_voice(settings)
    if with_gpu:
        _install_gpu_support(settings)
    _download_models(settings)
    if settings.assistant_enabled:
        _connect_assistant(settings)
    _start_service()
    heading(tr("Check"))
    return doctor.report(as_json=False)


def uninstall() -> None:
    settings, _ = config.load()
    _give_the_mouse_button_back()
    _systemctl("disable", "--now", SERVICE)
    claude_code.unregister_tools()
    links.remove()
    _systemctl("daemon-reload")
    heading(tr("Left for you to delete"))
    for path in (paths.DATA_DIR, paths.STATE_DIR, paths.CONFIG_DIR, settings.models_path, paths.REPOSITORY):
        detail(path)
    detail(f"docker rmi {settings.image}")
    detail("/etc/udev/rules.d/60-skylark.rules, /etc/modules-load.d/skylark.conf")


def _create_notes_about_the_user() -> None:
    notes = paths.ASSISTANT_PROJECT / "CLAUDE.local.md"
    if not notes.exists():
        shutil.copy(paths.ASSISTANT_PROJECT / "CLAUDE.local.example.md", notes)
        warn(tr("{path} is new: tell the assistant about yourself there", path=notes))


def _install_whisper(settings: Config) -> None:
    heading(tr("Whisper on the processor"))
    _install_python_packages(settings.cpu_python, "requirements-whisper-cpu.txt")


def _install_voice(settings: Config) -> None:
    heading(tr("The assistant's voice (Piper)"))
    _install_python_packages(settings.tts_python, "requirements-piper.txt")
    if settings.voice_path.exists():
        detail(settings.voice_path)
    elif settings.voice in VOICES:
        _try_download(lambda: downloads.voice(settings.voice), f"skylark fetch voice {settings.voice}")
    else:
        warn(tr("there is no voice file {path}", path=settings.voice_path))


def _install_gpu_support(settings: Config) -> None:
    heading(tr("Whisper on the graphics card"))
    match gpu.runtime(settings.gpu_runtime):
        case "docker" if gpu.image_exists(settings.image):
            detail(settings.image)
        case "docker" if not gpu.docker_answers():
            warn(tr("no access to Docker yet: log in again, then run skylark install --gpu"))
        case "docker":
            detail(tr("building {image} (downloads ROCm, 10 to 20 minutes)", image=settings.image))
            _run("docker", "build", "-t", settings.image, str(paths.REPOSITORY / "docker/whisper"))
        case "venv":
            _install_python_packages(settings.cpu_python, "requirements-whisper-nvidia.txt")
        case _:
            warn(
                tr("no AMD card with ROCm (/dev/kfd) and no NVIDIA card (nvidia-smi): the processor does it")
            )


def _download_models(settings: Config) -> None:
    heading(tr("Whisper's models"))
    names = [settings.cpu_model]
    if settings.mode != "cpu" and _gpu_is_ready(settings):
        names += [settings.gpu_model, settings.gpu_fallback_model]
    for name in dict.fromkeys(names):
        _try_download(lambda name=name: downloads.whisper(settings, name), f"skylark fetch whisper {name}")


def _gpu_is_ready(settings: Config) -> bool:
    match gpu.runtime(settings.gpu_runtime):
        case "docker":
            return gpu.image_exists(settings.image)
        case "venv":
            return gpu.cuda_env(Path(settings.cpu_python).expanduser()) is not None
        case _:
            return False


def _connect_assistant(settings: Config) -> None:
    heading(tr("The assistant in T3 Code"))
    command = t3.cli(settings)
    if command is None:
        warn(tr("No t3 command: dictation works, the assistant does not."))
        return
    project = str(Path(settings.assistant_project).expanduser())
    add = [command, "project", "add", "--title", tr("Voice assistant"), project]
    if _t3_answers(command, "thread", "list", "--json", "--project", project) or _t3_answers(*add):
        detail(project)
    else:
        warn(tr("Start T3 Code, then: {command}", command=" ".join(add)))
    claude_code.register_tools()


def _start_service() -> None:
    heading(tr("Service"))
    _systemctl("daemon-reload")
    _systemctl("enable", SERVICE)
    _systemctl("restart", SERVICE)
    deadline = time.monotonic() + _SECONDS_TO_START
    while not paths.SOCKET.exists() and time.monotonic() < deadline:
        time.sleep(0.1)


def _give_the_mouse_button_back() -> None:
    from skylark.input import solaar

    if solaar.button():
        solaar.disconnect()


def _install_python_packages(interpreter: str, requirements: str) -> None:
    python = Path(interpreter).expanduser()
    environment = python.parent.parent
    if not python.exists():
        _run("uv", "venv", "-q", "--python", _PYTHON_WITH_ALL_WHEELS, str(environment))
    _run("uv", "pip", "install", "-q", "--python", str(python), "-r", str(_REQUIREMENTS / requirements))
    detail(environment)


def _try_download(download, command: str) -> None:
    try:
        detail(download())
    except (OSError, ValueError) as error:
        warn(f"{tr('not downloaded: {error}', error=error)}: {command}")


def _t3_answers(*command: str) -> bool:
    try:
        return subprocess.run(command, capture_output=True, timeout=_T3_SECONDS).returncode == 0
    except subprocess.TimeoutExpired:
        return False


def _systemctl(*arguments: str) -> None:
    subprocess.run(["systemctl", "--user", *arguments], capture_output=True)


def _run(*command: str) -> None:
    subprocess.run(command, check=True)
