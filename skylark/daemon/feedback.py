from dataclasses import dataclass

from skylark.daemon.chimes import Chimes
from skylark.daemon.events import Events
from skylark.daemon.voice import Voice
from skylark.desktop.hud import Hud


@dataclass(frozen=True)
class Feedback:
    hud: Hud
    voice: Voice
    chimes: Chimes
    events: Events
