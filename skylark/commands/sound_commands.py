import re
import subprocess

from skylark.commands.done import Done
from skylark.commands.host import Host
from skylark.commands.media_players import MediaPlayers
from skylark.config import Config
from skylark.i18n import tr

_SPEAKERS = "@DEFAULT_AUDIO_SINK@"
_LOUDEST = "1.0"
_VOICE_VOLUMES = (0.1, 1.0)
_VOICE_SPEEDS = (0.75, 3.0)


class SoundCommands:
    def __init__(self, config: Config, host: Host) -> None:
        self._config = config
        self._host = host
        self._players = MediaPlayers()

    def volume(self, delta: int = 0, level: int | None = None, mute: bool | None = None) -> Done | None:
        if mute is not None:
            return _mute(mute)
        if level is not None:
            return _set_volume(f"{level}%")
        return _set_volume(f"{abs(delta)}%{'+' if delta > 0 else '-'}")

    def voice(self, volume: float | None = None, speed: float = 0) -> Done:
        if volume is not None:
            self._host.set_tts_volume(_changed(self._config.tts_volume, volume, _VOICE_VOLUMES))
            return Done(tr("Voice: {level:.0%}", level=self._config.tts_volume))
        self._host.set_tts_speed(_changed(self._config.tts_speed, speed, _VOICE_SPEEDS))
        return Done(
            tr("Voice speed: {speed:g}×", speed=self._config.tts_speed), tr("I speak at this speed now.")
        )

    def repeat(self) -> Done:
        last = self._host.speaker.last_text
        return Done(tr("Again"), last) if last else Done(tr("There is nothing to repeat"), ok=False)

    def media(self, what: str) -> Done:
        if not self._players.send(what):
            return Done(tr("Nothing is playing"), ok=False)
        texts = {"Pause": tr("Paused"), "Play": tr("Playing"), "Next": tr("Next"), "Previous": tr("Previous")}
        return Done(texts[what])


def _mute(on: bool) -> Done | None:
    if not _wpctl("set-mute", _SPEAKERS, "1" if on else "0"):
        return None
    return Done(tr("Muted") if on else tr("Sound on"))


def _set_volume(change: str) -> Done | None:
    if not _wpctl("set-volume", "-l", _LOUDEST, _SPEAKERS, change):
        return None
    now = subprocess.run(["wpctl", "get-volume", _SPEAKERS], capture_output=True, text=True, timeout=3).stdout
    level = re.search(r"[\d.]+", now)
    return Done(tr("Volume {level:.0%}", level=float(level[0])) if level else tr("Volume changed"))


def _wpctl(*arguments: str) -> bool:
    return subprocess.run(["wpctl", *arguments], check=False, timeout=3).returncode == 0


def _changed(now: float, change: float, limits: tuple[float, float]) -> float:
    lowest, highest = limits
    return round(min(highest, max(lowest, now + change)), 2)
