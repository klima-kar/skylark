from collections.abc import Callable
from dataclasses import dataclass

from skylark.assistant.later import Later
from skylark.assistant.routines import Routines
from skylark.daemon.messages import Handler
from skylark.daemon.voice import Voice
from skylark.desktop.hud import Hud


@dataclass(frozen=True)
class RunnerHost:
    hud: Hud
    speaker: Voice
    later: Later
    routines: Routines
    run_routine: Callable[[str], list[str]]
    desk_command: Handler
    set_tts_speed: Callable[[float], None]
    set_tts_volume: Callable[[float], None]
