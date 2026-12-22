import logging
import subprocess
import time
from collections.abc import Callable
from datetime import datetime

from skylark.commands.clock import spoken_date, spoken_span, spoken_time
from skylark.commands.done import Done
from skylark.commands.host import Host
from skylark.commands.intents import Intent
from skylark.commands.numbers import number
from skylark.commands.open_commands import OpenCommands
from skylark.commands.parser import parse, plain, routine_name
from skylark.commands.sound_commands import SoundCommands
from skylark.commands.window_commands import WindowCommands
from skylark.config import Config
from skylark.desktop.accessibility import ControlsError
from skylark.desktop.desk import Desk, DeskError
from skylark.desktop.hands import Ambiguous, Hands, Refused
from skylark.desktop.kwin import KWinError
from skylark.i18n import tr

__all__ = ["Done", "Runner"]

log = logging.getLogger("skylark.commands")

_REPEATABLE = {"scroll", "volume", "tab", "media", "voice"}
_REPEATABLE_SECONDS = 90
_NEEDS_THE_SCREEN = {
    "scroll",
    "window",
    "tab",
    "numbers",
    "number",
    "click",
    "open",
    "show",
    "search",
    "routine",
}
_NOT_SURELY_MEANT = (Refused, ControlsError, DeskError, KWinError, OSError, subprocess.SubprocessError)


class Runner:
    def __init__(self, desk: Desk, hands: Hands, config: Config, host: Host) -> None:
        self._desk = desk
        self._hands = hands
        self._config = config
        self._host = host
        self._last: tuple[float, Intent] | None = None
        windows = WindowCommands(desk, hands)
        opening = OpenCommands(desk, config, host, windows)
        sound = SoundCommands(config, host)
        self._handlers: dict[str, Callable[..., Done | None]] = {
            "scroll": windows.scroll,
            "window": windows.window,
            "tab": windows.tab,
            "click": windows.click,
            "numbers": windows.numbers,
            "number": windows.number,
            "clear": windows.clear,
            "open": opening.open,
            "show": opening.show,
            "search": opening.search,
            "volume": sound.volume,
            "voice": sound.voice,
            "repeat": sound.repeat,
            "media": sound.media,
            "routine": self._run_routine,
            "save_routine": self._save_routine,
            "remember": self._remember,
            "remind": self._remind,
            "time": self._tell_time,
            "date": self._tell_date,
            "lock": self._lock,
        }

    def understand(self, text: str) -> Intent | None:
        said = plain(text)
        if routine := self._routine_called({said, plain(routine_name(text))}):
            return {"do": "routine", "name": routine}
        if self._hands.numbers_shown and (chosen := number(said)) is not None:
            return {"do": "number", "n": chosen}
        intent = parse(text)
        return self._repeatable() if intent and intent["do"] == "again" else intent

    def run(self, intent: Intent) -> Done | None:
        name = intent["do"]
        arguments = {key: value for key, value in intent.items() if key != "do"}
        try:
            if name in _NEEDS_THE_SCREEN and self._desk.locked():
                return Done(tr("The screen is locked"), tr("The screen is locked."), ok=False)
            done = self._handlers[name](**arguments)
        except Ambiguous as several:
            count = self._hands.show_numbers(several.window, several.controls)
            return Done(tr("Which one? Say its number"), tr("{n} match. Say the number.", n=count))
        except _NOT_SURELY_MEANT as error:
            log.info("%s: %s", intent, error)
            return None
        if done and name in _REPEATABLE:
            self._last = (time.monotonic(), intent)
        return done

    def _routine_called(self, names: set[str]) -> str | None:
        return next((routine for routine in self._host.routines.all() if plain(routine) in names), None)

    def _repeatable(self) -> Intent | None:
        if self._last is None:
            return None
        done_at, intent = self._last
        return intent if time.monotonic() - done_at <= _REPEATABLE_SECONDS else None

    def _run_routine(self, name: str) -> Done:
        failed = self._host.run_routine(name)
        if not failed:
            return Done(tr("{name}: done", name=name), note=f"ran the routine “{name}”")
        return Done(
            tr("{name}: not everything worked", name=name),
            tr("This failed: {what}", what="; ".join(failed)[:200]),
            ok=False,
        )

    def _save_routine(self, name: str) -> Done | None:
        name = _capitalized(name)
        command = {"cmd": "routine", "op": "save", "name": name, "from_windows": True}
        saved = self._host.desk_command(command)["ok"]
        return Done(tr("Remembered: {text}", text=name)) if saved else None

    def _remember(self, text: str) -> Done | None:
        text = _capitalized(text)
        saved = self._host.desk_command({"cmd": "remember", "text": text})["ok"]
        return Done(tr("Remembered: {text}", text=text[:80])) if saved else None

    def _remind(self, seconds: int, text: str) -> Done:
        self._host.later.remind(time.time() + seconds, text)
        shown_span = spoken_span(seconds, self._config.ui)
        said_span = spoken_span(seconds, self._config.voice_language)
        return Done(
            tr("In {span}: {text}", span=shown_span, text=text or tr("time is up")),
            tr("All right, in {span}.", span=said_span) if self._desk.locked() else "",
        )

    def _tell_time(self) -> Done:
        now = datetime.now()
        return Done(f"{now:%H:%M}", spoken_time(now, self._config.voice_language))

    def _tell_date(self) -> Done:
        now = datetime.now()
        return Done(spoken_date(now, self._config.ui), spoken_date(now, self._config.voice_language))

    def _lock(self) -> Done:
        subprocess.run(["loginctl", "lock-session"], check=False, timeout=3)
        return Done(tr("Locking the screen"))


def _capitalized(text: str) -> str:
    return text[:1].upper() + text[1:]
