import logging
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from skylark.config import Config
from skylark.desktop import pointer
from skylark.desktop.accessibility import Control, Controls, ControlsError
from skylark.desktop.desk import Desk
from skylark.desktop.errors import Ambiguous, DeskError, Refused
from skylark.desktop.guard import Guard
from skylark.desktop.named_controls import NamedControls
from skylark.desktop.numbers import Numbers
from skylark.desktop.windows import Window
from skylark.i18n import tr
from skylark.input.typer import Typer

__all__ = ["Ambiguous", "Hands", "Refused"]

log = logging.getLogger("skylark.hands")

PIXELS_OF_A_TAKEOVER = 200
LONGEST_WAIT_SECONDS = 10.0
STOP_CHECK_SECONDS = 0.1
MOUSE_STEPS = (*pointer.ACTIONS, "click_on")
KEYBOARD_STEPS = ("type", "keys")
STEPS_THAT_IGNORE_THE_MOUSE = ("wait", "open_url")
CHECKED_CLICKS = ("click", "double_click", "middle_click")

Step = dict[str, Any]


@dataclass
class _Batch:
    by_user: bool
    stops_before: int
    done: int = 0
    notes: list[str] = field(default_factory=list)
    mouse_left_at: tuple[int, int] | None = None


class Hands:
    def __init__(
        self,
        desk: Desk,
        typer: Typer,
        controls: Controls,
        config: Config,
        busy: Callable[[], str | None] = lambda: None,
        said: Callable[[], str] = lambda: "",
    ) -> None:
        self._desk = desk
        self._typer = typer
        self._config = config
        self._busy = busy
        self._guard = Guard(desk, controls, said)
        self._named_controls = NamedControls(desk, controls, self._guard)
        self._numbers = Numbers(desk, self._named_controls)
        self._stops = 0
        self._one_batch_at_a_time = threading.Lock()
        self._steps: dict[str, Callable[[Step, _Batch], str | None]] = {
            **dict.fromkeys(pointer.ACTIONS, self._point),
            "click_on": self._click_on,
            "type": self._type,
            "keys": self._press_keys,
            "open_url": self._open_url,
            "wait": self._wait,
        }

    def stop(self) -> None:
        self._stops += 1

    def grant(self) -> None:
        self._guard.grant()

    def use_grant(self) -> bool:
        return self._guard.use_grant()

    def act(self, steps: list[Step], by_user: bool = False) -> dict:
        batch = _Batch(by_user, self._stops)
        with self._one_batch_at_a_time:
            for step in steps:
                try:
                    self._do(step, batch)
                except (Refused, ControlsError, DeskError) as error:
                    log.info("step %d %s: %s", batch.done + 1, step.get("action"), error)
                    return {"ok": False, "done": batch.done, "error": str(error)}
        reply = {"ok": True, "done": batch.done}
        return {**reply, "notes": batch.notes} if batch.notes else reply

    def list_controls(self, window: str | None = None, query: str | None = None, limit: int = 80) -> dict:
        return self._named_controls.described(window, query, limit)

    def click_on(
        self,
        name: str,
        window: str | None = None,
        role: str | None = None,
        nth: int | None = None,
        button: str = "click",
        by_user: bool = False,
    ) -> Control:
        return self._named_controls.click(name, window, role, nth, button, by_user)

    @property
    def numbers_shown(self) -> bool:
        return self._numbers.shown

    def show_numbers(self, window: Window | None = None, controls: list[Control] | None = None) -> int:
        return self._numbers.show(window, controls)

    def click_number(self, number: int) -> Control:
        return self._numbers.click(number)

    def hide_numbers(self) -> None:
        self._numbers.hide()

    def _do(self, step: Step, batch: _Batch) -> None:
        action = str(step.get("action") or "")
        self._check_the_user_lets_go_on(action, batch)
        if action not in self._steps:
            raise Refused(f"unknown step: {action!r}")
        if note := self._steps[action](step, batch):
            batch.notes.append(note)
        batch.done += 1
        if action in MOUSE_STEPS:
            batch.mouse_left_at = self._desk.cursor_global()
        elif action not in KEYBOARD_STEPS:
            batch.mouse_left_at = None

    def _check_the_user_lets_go_on(self, action: str, batch: _Batch) -> None:
        if self._stopped(batch):
            raise Refused("the user said stop: interrupted, do nothing more")
        if not batch.by_user and (reason := self._busy()):
            raise Refused(reason)
        if action not in STEPS_THAT_IGNORE_THE_MOUSE and self._user_took_the_mouse(batch):
            raise Refused(
                "the user has taken the mouse: interrupted. Look at the screen before you do anything else, "
                "and if it is not clear what they want, ask"
            )

    def _stopped(self, batch: _Batch) -> bool:
        return self._stops != batch.stops_before

    def _user_took_the_mouse(self, batch: _Batch) -> bool:
        left_at = batch.mouse_left_at
        now = self._desk.cursor_global() if left_at else None
        if not left_at or not now:
            return False
        return max(abs(now[0] - left_at[0]), abs(now[1] - left_at[1])) > PIXELS_OF_A_TAKEOVER

    def _point(self, step: Step, batch: _Batch) -> None:
        action, monitor, x, y = step["action"], step.get("monitor"), step.get("x"), step.get("y")
        if action in CHECKED_CLICKS and not batch.by_user:
            self._guard.check_point(*self._desk.monitor(monitor).to_global(x or 0, y or 0))
        _check(self._desk.pointer(action, monitor, x, y, int(step.get("amount") or 3)))

    def _click_on(self, step: Step, batch: _Batch) -> str:
        clicked = self.click_on(
            str(step.get("name") or ""),
            step.get("window"),
            step.get("role"),
            step.get("nth"),
            str(step.get("button") or "click"),
            batch.by_user,
        )
        return f"clicked {clicked['role']} “{clicked['name']}”"

    def _type(self, step: Step, batch: _Batch) -> None:
        text = str(step.get("text") or "")
        if not self._typer.type(text, self._config.type_delay_ms):
            interrupted = self._stopped(batch)
            raise Refused(tr("typing was interrupted") if interrupted else tr("the text could not be typed"))
        self._guard.typed(text)
        if step.get("press_enter"):
            self._combo("enter", batch)

    def _press_keys(self, step: Step, batch: _Batch) -> None:
        self._combo(str(step.get("combo") or ""), batch)

    def _combo(self, combo: str, batch: _Batch) -> None:
        if not batch.by_user:
            self._guard.check_combo(combo)
        _check(self._desk.combo(combo))
        self._guard.pressed(combo)

    def _open_url(self, step: Step, _batch: _Batch) -> None:
        _check(self._desk.open_url(str(step.get("url") or "")))

    def _wait(self, step: Step, batch: _Batch) -> None:
        seconds = min(max(float(step.get("seconds", 0.2)), 0.0), LONGEST_WAIT_SECONDS)
        deadline = time.monotonic() + seconds
        while (left := deadline - time.monotonic()) > 0 and not self._stopped(batch):
            time.sleep(min(left, STOP_CHECK_SECONDS))


def _check(reply: dict) -> None:
    if not reply.get("ok"):
        raise Refused(str(reply.get("error")))
