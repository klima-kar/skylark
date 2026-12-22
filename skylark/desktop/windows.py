import json
import logging
import re
import time
from typing import Any

from skylark.desktop.applications import App, names_of, start
from skylark.desktop.geometry import Box
from skylark.desktop.kwin import KWin
from skylark.matching import fold, same_name, score, words

log = logging.getLogger("skylark.windows")

ACTIONS = (
    "focus",
    "move",
    "maximize",
    "restore",
    "minimize",
    "fullscreen",
    "left_half",
    "right_half",
    "close",
)
POORLY_NAMED = 0.6
SECONDS_TO_SETTLE = 0.6
SECONDS_TO_CLOSE = 1.5
SETTLING_PAUSE = 0.1
LAUNCH_PAUSE = 0.25
WORDS_LEFT_UNSAID = 1
_TITLE_SEPARATORS = re.compile(r"\s[-–|/·:]\s|—|: ")

_LIST = """
return workspace.stackingOrder.filter(function (window) {
  return !window.deleted && (window.normalWindow && !window.skipTaskbar || window.dialog);
}).reverse().map(function (window) {
  var frame = window.frameGeometry, surface = window.bufferGeometry;
  return {
    id: String(window.internalId), pid: window.pid, title: window.caption,
    app: window.desktopFileName || window.resourceClass, cls: window.resourceClass,
    screen: window.output ? window.output.name : "",
    x: frame.x, y: frame.y, w: frame.width, h: frame.height, bx: surface.x, by: surface.y,
    active: window.active, minimized: window.minimized,
    maximized: window.maximizeMode === 3, fullscreen: window.fullScreen
  };
});
"""
_ACT = """
var id = %(id)s, action = %(action)s, screen = %(screen)s;
var window = workspace.windowList().filter(function (open) { return String(open.internalId) === id; })[0];
if (!window) throw "the window is gone";
if (action === "close") { window.closeWindow(); return true; }
if (action === "minimize") { window.minimized = true; return true; }
window.minimized = false;
var half = action === "left_half" || action === "right_half";
if (window.fullScreen && (screen || half || action === "restore")) window.fullScreen = false;
if (screen && window.output.name !== screen) {
  var output = workspace.screens.filter(function (connected) { return connected.name === screen; })[0];
  if (!output) throw "there is no monitor " + screen;
  workspace.sendClientToScreen(window, output);
}
if (action === "restore" || half) window.setMaximize(false, false);
if (action === "maximize") window.setMaximize(true, true);
if (action === "fullscreen") window.fullScreen = true;
if (half) {
  var free = workspace.clientArea(KWin.MaximizeArea, window), width = Math.floor(free.width / 2);
  var left = action === "left_half" ? free.x : free.x + free.width - width;
  window.frameGeometry = {x: left, y: free.y, width: width, height: free.height};
}
workspace.activeWindow = window;
workspace.raiseWindow(window);
return true;
"""

_PLACE = """
var id = %(id)s, place = %(place)s;
var window = workspace.windowList().filter(function (open) { return String(open.internalId) === id; })[0];
if (!window) throw "the window is gone";
window.minimized = false;
if (window.fullScreen) window.fullScreen = false;
window.setMaximize(false, false);
var output = workspace.screens.filter(function (connected) { return connected.name === place.screen; })[0];
if (!output) return false;
if (window.output.name !== place.screen) workspace.sendClientToScreen(window, output);
window.frameGeometry = {x: place.x, y: place.y, width: place.w, height: place.h};
if (place.maximized) window.setMaximize(true, true);
if (place.fullscreen) window.fullScreen = true;
return true;
"""


class Window(Box):
    id: str
    pid: int
    title: str
    app: str
    cls: str
    screen: str
    bx: float
    by: float
    active: bool
    minimized: bool
    maximized: bool
    fullscreen: bool


TopmostFirst = list[Window]


class Windows:
    def __init__(self, kwin: KWin) -> None:
        self.kwin = kwin

    def list(self) -> TopmostFirst:
        return self.kwin.run(_LIST)

    def by_id(self, window_id: str) -> Window | None:
        return next((window for window in self.list() if window["id"] == window_id), None)

    def active(self) -> Window | None:
        return next((window for window in self.list() if window["active"]), None)

    def find(self, query: str) -> TopmostFirst:
        windows = self.list()
        if exact := [window for window in windows if window["id"] == query]:
            return exact
        rated = [(_likeness(query, window), window) for window in windows]
        good = [match for match in rated if match[0] >= POORLY_NAMED]
        return [window for _, window in sorted(good, key=lambda match: -match[0])]

    def of_app(self, names: tuple[str, ...]) -> TopmostFirst:
        wanted = {fold(name) for name in names if name}
        return [window for window in self.list() if {fold(window["app"]), fold(window["cls"])} & wanted]

    def act(self, window_id: str, action: str, screen: str | None = None) -> Window | None:
        after = self._act_and_watch(window_id, action, screen)
        returned_to_its_old_monitor = bool(after and screen and after["screen"] != screen)
        return self._act_and_watch(window_id, action, screen) if returned_to_its_old_monitor else after

    def place(self, window_id: str, place: dict[str, Any]) -> None:
        self.kwin.run(_PLACE % {"id": json.dumps(window_id), "place": json.dumps(place)})

    def raise_window(self, window_id: str) -> None:
        self._act(window_id, "focus", None)

    def raise_app(self, names: tuple[str, ...]) -> None:
        topmost = next(iter(self.of_app(names)), None)
        if topmost and not topmost["active"]:
            self._act(topmost["id"], "focus", None)

    def launch(self, app: App, wait: float) -> Window | None:
        before = {window["id"] for window in self.list()}
        start(app.id)
        log.info("launch: %s", app.id)
        deadline = time.monotonic() + wait
        while time.monotonic() < deadline:
            time.sleep(LAUNCH_PAUSE)
            for window in self.of_app((app.id, app.wm_class)):
                if window["id"] not in before:
                    return window
        opened = [window for window in self.list() if window["id"] not in before]
        return opened[0] if len(opened) == 1 else None

    def _act(self, window_id: str, action: str, screen: str | None) -> None:
        arguments = {"id": window_id, "action": action, "screen": screen}
        self.kwin.run(_ACT % {name: json.dumps(value) for name, value in arguments.items()})

    def _act_and_watch(self, window_id: str, action: str, screen: str | None) -> Window | None:
        self._act(window_id, action, screen)
        closing = action == "close"
        deadline = time.monotonic() + (SECONDS_TO_CLOSE if closing else SECONDS_TO_SETTLE)
        now = None
        while time.monotonic() < deadline:
            time.sleep(SETTLING_PAUSE)
            before, now = now, self.by_id(window_id)
            if now is None or (now == before and not closing):
                break
        return now


def application(window: Window) -> str:
    return f"{window['app']} {window['cls']} {names_of(window['app'])}"


def is_called(window: Window, name: str) -> bool:
    return same_name(name, application(window)) or is_titled(window, name)


def is_titled(window: Window, name: str) -> bool:
    longest = len(words(name)) + WORDS_LEFT_UNSAID
    parts = (part for part in _TITLE_SEPARATORS.split(window["title"]) if len(words(part)) <= longest)
    return any(same_name(name, part) for part in parts)


def _likeness(query: str, window: Window) -> float:
    return max(score(query, application(window)), 0.9 * score(query, window["title"]))
