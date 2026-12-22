from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from skylark.config import Config
from skylark.daemon.text_output import Modifiers
from skylark.daemon.threads import Threads
from skylark.desktop.accessibility import Controls
from skylark.desktop.desk import Desk
from skylark.input import modifiers
from skylark.input.modifiers import EscWatch
from skylark.input.shortcuts import Shortcuts
from skylark.input.typer import Typer
from skylark.speech.backend import Backend
from skylark.speech.recorder import Recorder
from skylark.speech.sounds import Sounds
from skylark.voice.speaker import Speaker


@dataclass(frozen=True)
class Equipment:
    typer: Callable[[], Typer] = Typer
    modifiers: Modifiers = modifiers
    escape_key: Callable[[Callable[[], bool], Callable[[], object]], EscWatch] = EscWatch
    shortcuts: Callable[[], Shortcuts] = Shortcuts
    recorder: Callable[..., Recorder] = Recorder
    sounds: Callable[[Path, float], Sounds] = Sounds
    speaker: Callable[[Path, Path], Speaker] = Speaker
    backend: Callable[..., Backend] = Backend
    desk: Callable[..., Desk] = Desk
    controls: Callable[[], Controls] = Controls
    threads: Callable[[Config], Threads] = Threads
