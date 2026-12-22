import logging
import time
from dataclasses import dataclass
from pathlib import Path

from skylark.assistant.memory import Memory
from skylark.assistant.turns import Turns
from skylark.config import Config
from skylark.daemon.messages import Handler, Message, Reply, failure, text
from skylark.daemon.reminders import Reminders
from skylark.daemon.replies import Replies
from skylark.daemon.routines import RoutineRequests
from skylark.daemon.voice import Voice
from skylark.desktop.accessibility import ControlsError
from skylark.desktop.desk import Desk, DeskError
from skylark.desktop.hands import Hands, Refused
from skylark.desktop.kwin import KWinError
from skylark.desktop.sound import Sound
from skylark.i18n import tr

LOOK_DELAY_SECONDS = 0.15
LONGEST_LOOK_DELAY_SECONDS = 5.0
OVERLAY_SECONDS = 8
CONFIRMATION_SECONDS = 30

log = logging.getLogger("skylark")


@dataclass(frozen=True)
class Command:
    run: Handler
    needs_unlocked_screen: bool = False
    shows_the_screen: bool = False
    may_look_after: bool = False


class DesktopRequests:
    def __init__(
        self,
        settings: Config,
        desk: Desk,
        hands: Hands,
        turns: Turns,
        replies: Replies,
        routines: RoutineRequests,
        reminders: Reminders,
        sound: Sound,
        voice: Voice,
    ) -> None:
        self._settings = settings
        self._desk = desk
        self._hands = hands
        self._turns = turns
        self._replies = replies
        self._sound = sound
        self._voice = voice
        self.commands = {
            "screen": Command(self._screen, needs_unlocked_screen=True, shows_the_screen=True),
            "cursor": Command(self._cursor, shows_the_screen=True),
            "monitors": Command(self._monitors),
            "windows": Command(self._windows),
            "find_page": Command(self._find_page),
            "open_url": Command(self._open_url, needs_unlocked_screen=True, may_look_after=True),
            "window": Command(self._window, needs_unlocked_screen=True, may_look_after=True),
            "open_app": Command(self._open_app, needs_unlocked_screen=True, may_look_after=True),
            "act": Command(self._act, needs_unlocked_screen=True, may_look_after=True),
            "click_on": Command(self._click_on, needs_unlocked_screen=True, may_look_after=True),
            "pointer": Command(self._pointer, needs_unlocked_screen=True, may_look_after=True),
            "keys": Command(self._keys, needs_unlocked_screen=True, may_look_after=True),
            "controls": Command(self._controls, needs_unlocked_screen=True),
            "confirm": Command(self._confirm, needs_unlocked_screen=True),
            "overlay": Command(self._overlay),
            "speak": Command(self._speak),
            "sound": Command(self._change_sound),
            "voice": Command(self._change_voice),
            "remember": Command(self._remember),
            "routine": Command(routines.answer),
            "remind": Command(reminders.remind),
            "notify_when_done": Command(reminders.watch),
        }

    def answer(self, message: Message) -> Reply:
        name = str(message["cmd"])
        if refusal := self._turns.tool(name, message):
            return failure(refusal)
        try:
            return self._run(self.commands[name], message)
        except (DeskError, KWinError, Refused, ControlsError) as error:
            return failure(error)
        except Exception as error:
            log.exception("desk %s", name)
            return failure(f"{type(error).__name__}: {error}")

    def _run(self, command: Command, message: Message) -> Reply:
        if command.shows_the_screen and not self._settings.screen_share:
            return failure("the user has switched the screen view off (settings, Screen and privacy)")
        if command.needs_unlocked_screen and self._desk.locked():
            return failure("the screen is locked: the user has to unlock it first")
        reply = command.run(message)
        wants_a_look = command.may_look_after and message.get("look_after")
        if not (wants_a_look and reply.get("ok") and self._settings.screen_share):
            return reply
        return reply | self._look_after(message)

    def _look_after(self, message: Message) -> Reply:
        delay = float(message.get("look_delay", LOOK_DELAY_SECONDS))
        time.sleep(min(max(delay, 0.0), LONGEST_LOOK_DELAY_SECONDS))
        screenshot = self._desk.screenshot(str(message["look_after"]))
        return {part: screenshot.get(part) for part in ("shots", "cursor", "note")}

    def _screen(self, message: Message) -> Reply:
        return self._desk.screenshot(text(message, "monitor", "cursor"))

    def _cursor(self, _message: Message) -> Reply:
        return self._desk.cursor()

    def _monitors(self, _message: Message) -> Reply:
        return self._desk.monitor_list()

    def _windows(self, _message: Message) -> Reply:
        return self._desk.window_list()

    def _find_page(self, message: Message) -> Reply:
        limit, open_best = int(message.get("limit") or 5), bool(message.get("open"))
        return self._desk.find_page(text(message, "query"), limit, open_best, message.get("browser"))

    def _open_url(self, message: Message) -> Reply:
        return self._desk.open_url(text(message, "url"), message.get("browser"))

    def _window(self, message: Message) -> Reply:
        return self._desk.window(
            text(message, "query"), text(message, "action", "focus"), message.get("monitor")
        )

    def _open_app(self, message: Message) -> Reply:
        return self._desk.open_app(text(message, "query"), message.get("monitor"), bool(message.get("new")))

    def _act(self, message: Message) -> Reply:
        return self._hands.act(list(message.get("steps") or []))

    def _click_on(self, message: Message) -> Reply:
        return self._hands.act([{**message, "action": "click_on"}])

    def _pointer(self, message: Message) -> Reply:
        return self._hands.act([{**message, "action": text(message, "action", "click")}])

    def _keys(self, message: Message) -> Reply:
        return self._hands.act([{**message, "action": "keys" if message.get("combo") else "type"}])

    def _controls(self, message: Message) -> Reply:
        limit = int(message.get("limit") or 80)
        return self._hands.list_controls(message.get("window"), message.get("query"), limit)

    def _confirm(self, message: Message) -> Reply:
        seconds = float(message.get("timeout") or CONFIRMATION_SECONDS)
        reply = self._desk.confirm(str(message.get("text") or tr("May I?")), seconds)
        if reply["answer"] == "yes":
            self._hands.grant()
        return reply

    def _overlay(self, message: Message) -> Reply:
        if message.get("clear"):
            return self._desk.clear()
        seconds = float(message.get("seconds", OVERLAY_SECONDS))
        return self._desk.draw(list(message.get("items") or []), seconds, bool(message.get("replace", True)))

    def _speak(self, message: Message) -> Reply:
        words = text(message, "text").strip()
        if not words:
            return failure("empty text")
        heard = self._replies.speak(words, wait=bool(message.get("wait")))
        return {"ok": True} if heard else {"ok": True, "muted": True}

    def _change_sound(self, message: Message) -> Reply:
        return {"ok": True, "state": self._sound.do(text(message, "action"), message.get("percent"))}

    def _change_voice(self, message: Message) -> Reply:
        if message.get("speed"):
            self._voice.set_speed(float(message["speed"]))
        if message.get("volume"):
            self._voice.set_volume(float(message["volume"]))
        return {"ok": True, "speed": self._settings.tts_speed, "volume": self._settings.tts_volume}

    def _remember(self, message: Message) -> Reply:
        memory = memory_of(self._settings)
        fact = text(message, "text")
        return memory.forget(fact) if message.get("forget") else memory.remember(fact)


def memory_of(settings: Config) -> Memory:
    return Memory(Path(settings.assistant_project).expanduser() / "MEMORY.local.md")
