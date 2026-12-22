import re
import subprocess

from skylark.desktop.errors import DeskError
from skylark.desktop.media_players import MediaPlayers

SPEAKERS = "@DEFAULT_AUDIO_SINK@"
LOUDEST = "1.0"
USUAL_STEP = 10
PLAYER_COMMANDS = {"pause": "Pause", "play": "Play", "next": "Next", "previous": "Previous"}


class Sound:
    def __init__(self) -> None:
        self._players = MediaPlayers()

    def do(self, action: str, percent: int | None = None) -> str:
        if action in PLAYER_COMMANDS:
            if not self._players.send(PLAYER_COMMANDS[action]):
                raise DeskError("nothing is playing")
            return f"{action}: done"
        match action:
            case "mute" | "unmute":
                _wpctl("set-mute", SPEAKERS, "1" if action == "mute" else "0")
            case "volume":
                if percent is None:
                    raise DeskError("volume: give percent")
                self.set_volume(percent)
            case "louder" | "quieter":
                sign = "+" if action == "louder" else "-"
                _wpctl("set-volume", "-l", LOUDEST, SPEAKERS, f"{percent or USUAL_STEP}%{sign}")
            case _:
                raise DeskError(f"unknown action: {action}")
        return _volume_now()

    def set_volume(self, percent: int) -> None:
        _wpctl("set-volume", "-l", LOUDEST, SPEAKERS, f"{percent}%")


def _volume_now() -> str:
    said = _wpctl("get-volume", SPEAKERS)
    level = re.search(r"[\d.]+", said)
    muted = ", muted" if "MUTED" in said else ""
    return f"volume {float(level[0]):.0%}{muted}" if level else "volume unknown"


def _wpctl(*arguments: str) -> str:
    try:
        return subprocess.run(
            ["wpctl", *arguments], check=True, capture_output=True, text=True, timeout=3
        ).stdout
    except (OSError, subprocess.SubprocessError) as error:
        raise DeskError(f"the volume cannot be changed: {error}") from error
