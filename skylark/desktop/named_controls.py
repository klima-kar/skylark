import logging
import time

from skylark.desktop import targets
from skylark.desktop.accessibility import Control, Controls
from skylark.desktop.background import in_background
from skylark.desktop.desk import Desk
from skylark.desktop.errors import Ambiguous, Refused
from skylark.desktop.geometry import center
from skylark.desktop.guard import Guard
from skylark.desktop.pointer import BUTTONS
from skylark.desktop.screens import Monitor
from skylark.desktop.windows import Window
from skylark.i18n import tr
from skylark.matching import words

log = logging.getLogger("skylark.controls")

MARK_SECONDS = 0.9
MOST_LISTED_MATCHES = 12
DESCRIBED = ("role", "name", "edit", "checked", "selected", "focused", "disabled")


class NamedControls:
    def __init__(self, desk: Desk, controls: Controls, guard: Guard) -> None:
        self._desk = desk
        self._controls = controls
        self._guard = guard

    def window(self, query: str | None = None) -> Window:
        named = bool(query) and query.strip().lower() != "active"
        windows = self._desk.windows.find(query) if named else self._desk.windows.list()
        shown = [window for window in windows if not window["minimized"]]
        if not shown:
            raise Refused(
                tr("there is no open window “{name}”", name=query) if named else tr("no window is open")
            )
        if named:
            return shown[0]
        return next((window for window in shown if window["active"]), shown[0])

    def visible_in(self, window: Window) -> list[Control]:
        started = time.monotonic()
        controls = targets.without_repeats(self._controls.list(window))
        log.debug("%d controls in %.2f s", len(controls), time.monotonic() - started)
        return controls

    def described(self, window_query: str | None, query: str | None, limit: int) -> dict:
        window = self.window(window_query)
        controls = found = self.visible_in(window)
        if query:
            found = [control for score, control in targets.rated(query, controls) if score > 0]
        return {
            "ok": True,
            "window": self._desk.describe_window(window),
            "total": len(controls),
            "controls": [self._describe(control) for control in found[:limit]],
        }

    def click(
        self,
        name: str,
        window_query: str | None = None,
        role: str | None = None,
        nth: int | None = None,
        button: str = "click",
        by_user: bool = False,
    ) -> Control:
        if not words(name):
            raise Refused("give the name of what to click")
        window = self.window(window_query)
        control = self._choose(name, window, targets.of_kind(self.visible_in(window), role), nth)
        if control.get("disabled"):
            raise Refused(tr("“{name}” is disabled now", name=control["name"]))
        if not by_user:
            self._guard.check_control(control, window)
        self.press(control, window, button)
        return control

    def press(self, control: Control, window: Window, button: str = "click") -> None:
        if not window["active"]:
            self._desk.windows.act(window["id"], "focus")
        spot = self._desk.spot(*center(control))
        if spot is None:
            raise Refused(tr("this is on a monitor the assistant does not use"))
        mark = _box(control, spot.monitor)
        in_background("mark", lambda: self._desk.draw([mark], seconds=MARK_SECONDS, replace=False))
        action = button if button in BUTTONS else "click"
        reply = self._desk.pointer(action, spot.monitor.alias, spot.x, spot.y)
        if not reply["ok"]:
            raise Refused(reply["error"])

    def _choose(self, name: str, window: Window, controls: list[Control], nth: int | None) -> Control:
        matching = targets.candidates(name, controls)
        if not matching:
            raise targets.not_found(name, window["title"], controls)
        if nth:
            return targets.nth_of(matching, nth)
        if len(matching) > 1:
            raise self._ambiguous(window, matching)
        return matching[0]

    def _ambiguous(self, window: Window, controls: list[Control]) -> Ambiguous:
        listed = enumerate(controls[:MOST_LISTED_MATCHES], 1)
        lines = "; ".join(f"{number}. {self._in_words(control)}" for number, control in listed)
        return Ambiguous(f"several match: {lines}. Give a fuller name or nth", window, controls)

    def _in_words(self, control: Control) -> str:
        spot = self._desk.spot(*center(control))
        where = f" ({spot.monitor.alias} {spot.x},{spot.y})" if spot else ""
        return f"{control['role']} “{control['name'][:50]}”{where}"

    def _describe(self, control: Control) -> dict:
        description = {key: control[key] for key in DESCRIBED if key in control}
        if spot := self._desk.spot(*center(control)):
            description |= {"monitor": spot.monitor.alias, "x": spot.x, "y": spot.y}
        return description


def _box(control: Control, monitor: Monitor) -> dict:
    scale = monitor.scale
    return {
        "type": "box",
        "monitor": monitor.alias,
        "color": "violet",
        "x": (control["x"] - monitor.x) * scale,
        "y": (control["y"] - monitor.y) * scale,
        "w": control["w"] * scale,
        "h": control["h"] * scale,
    }
