from collections.abc import Callable
from typing import Any

from skylark.assistant.routines import Routines
from skylark.daemon.feedback import Feedback
from skylark.daemon.messages import Message, Reply, failure, text
from skylark.desktop.desk import Desk, DeskError
from skylark.desktop.hands import Hands
from skylark.desktop.kwin import KWinError
from skylark.desktop.windows import Window
from skylark.i18n import tr

Step = dict[str, Any]

DEFAULT_VOLUME = 40
HAND_STEPS = ("open_url", "wait", "keys", "type", "click_on")
STEP_DETAILS = ("app", "window", "query", "url", "name", "text", "combo")


class RoutinePlayer:
    def __init__(
        self,
        routines: Routines,
        desk: Desk,
        hands: Hands,
        feedback: Feedback,
        set_volume: Callable[[int], object],
    ) -> None:
        self._routines = routines
        self._desk = desk
        self._hands = hands
        self._hud = feedback.hud
        self._voice = feedback.voice
        self._set_volume = set_volume
        self._stops = 0
        self._actions: dict[str, Callable[[Step], str | None]] = {
            "open_app": self._open_app,
            "window": self._arrange_window,
            "find_page": self._open_page,
            "volume": self._change_volume,
            "say": self._say,
        } | dict.fromkeys(HAND_STEPS, self._use_hands)

    @property
    def actions(self) -> list[str]:
        return list(self._actions)

    def stop(self) -> None:
        self._stops += 1

    def play(self, name: str) -> list[str]:
        failed: list[str] = []
        stops = self._stops
        for step in self._routines.all().get(name, []):
            if self._stops != stops:
                return [*failed, tr("interrupted")]
            details = " ".join(str(step[detail]) for detail in STEP_DETAILS if step.get(detail))
            self._hud.show(name, details[:80])
            if problem := self._attempt(step):
                failed.append(problem)
        return failed

    def _attempt(self, step: Step) -> str | None:
        act = self._actions.get(str(step.get("action")), self._use_hands)
        try:
            return act(step)
        except (DeskError, KWinError, ValueError) as error:
            return str(error)

    def _open_app(self, step: Step) -> str | None:
        opened = self._desk.open_app(text(step, "app"), step.get("monitor"))
        window = opened.get("window")
        if not window:
            return tr("{name} has not shown up yet", name=opened["app"])
        if step.get("then"):
            self._desk.window(window["id"], str(step["then"]))
        return None

    def _arrange_window(self, step: Step) -> None:
        self._desk.window(text(step, "window", "active"), text(step, "do", "focus"), step.get("monitor"))

    def _open_page(self, step: Step) -> str | None:
        if self._desk.find_page(text(step, "query"), open_best=True).get("opened"):
            return None
        return tr("the page {name} was not found", name=step.get("query"))

    def _change_volume(self, step: Step) -> None:
        self._set_volume(int(step.get("level") or DEFAULT_VOLUME))

    def _say(self, step: Step) -> None:
        self._voice.say(text(step, "text"), wait=True)

    def _use_hands(self, step: Step) -> str | None:
        done = self._hands.act([step], by_user=True)
        return None if done["ok"] else done["error"]


class RoutineRequests:
    def __init__(self, routines: Routines, player: RoutinePlayer, desk: Desk) -> None:
        self._routines = routines
        self._player = player
        self._desk = desk

    def answer(self, message: Message) -> Reply:
        operation, name = text(message, "op", "list"), text(message, "name").strip()
        if operation == "list":
            return {"ok": True, "routines": self._routines.all()}
        if not name:
            return failure("give the routine's name")
        match operation:
            case "run":
                return self._run(name)
            case "delete":
                return self._delete(name)
            case "save":
                own_steps = list(message.get("steps") or [])
                from_windows = self._open_windows_as_steps() if message.get("from_windows") else []
                return self._save(name, [*from_windows, *own_steps])
            case _:
                return failure(f"unknown operation: {operation}")

    def _run(self, name: str) -> Reply:
        known = self._routines.find(name)
        if known is None:
            names = ", ".join(self._routines.all()) or "–"
            return failure(tr("there is no routine “{name}”. There are: {names}", name=name, names=names))
        failed = self._player.play(known)
        return failure(tr("this failed: {what}", what="; ".join(failed))) if failed else {"ok": True}

    def _delete(self, name: str) -> Reply:
        if self._routines.delete(name):
            return {"ok": True}
        return failure(tr("there is no routine “{name}”", name=name))

    def _save(self, name: str, steps: list[Step]) -> Reply:
        if not steps:
            return failure("a routine without steps")
        possible = self._player.actions
        unknown = [step.get("action") for step in steps if step.get("action") not in possible]
        if unknown:
            return failure(f"unknown steps: {unknown}; possible: {', '.join(possible)}")
        return {"ok": True, "replaced": self._routines.save(name, steps), "steps": steps}

    def _open_windows_as_steps(self) -> list[Step]:
        lowest_first = reversed(self._desk.windows.list())
        by_app: dict[str, Step] = {}
        for window in lowest_first:
            if window["app"] and not window["minimized"]:
                by_app.setdefault(window["app"], self._step_to_reopen(window))
        return list(by_app.values())

    def _step_to_reopen(self, window: Window) -> Step:
        step = {"action": "open_app", "app": window["app"]}
        monitors = self._desk.monitors.values()
        if monitor := next((monitor for monitor in monitors if monitor.name == window["screen"]), None):
            step["monitor"] = monitor.alias
        if window["fullscreen"] or window["maximized"]:
            step["then"] = "fullscreen" if window["fullscreen"] else "maximize"
        return step
