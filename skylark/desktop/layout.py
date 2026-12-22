import logging
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from skylark.desktop.applications import find_apps, start
from skylark.desktop.windows import Window, Windows

log = logging.getLogger("skylark.layout")

Place = dict[str, Any]

SECONDS_TO_START = 25
SECONDS_TO_STAY_PUT = 2
LOOK_EVERY_SECONDS = 0.4
PIXELS_OFF = 8
MOST_ATTEMPTS = 6
_GEOMETRY = ("x", "y", "w", "h")
_KEPT = ("app", "screen", *_GEOMETRY, "maximized", "fullscreen")


@dataclass
class _Spot:
    place: Place
    window: str = ""
    was_open: bool = False
    attempts: int = 0
    right_since: float | None = None


@dataclass
class _Opened:
    spots: list[_Spot]
    left_alone: set[str] = field(default_factory=set)
    starts: int = 0


class Layout:
    def __init__(self, windows: Windows) -> None:
        self._windows = windows

    def now(self) -> list[Place]:
        lowest_first = reversed(self._windows.list())
        return [
            {name: window[name] for name in _KEPT}
            for window in lowest_first
            if window["app"] and not window["minimized"]
        ]

    def restore(self, places: list[Place], interrupted: Callable[[], bool] = lambda: False) -> list[str]:
        spots = [_Spot(place) for place in places]
        apps: dict[str, _Opened] = {}
        for spot in spots:
            apps.setdefault(spot.place["app"], _Opened([])).spots.append(spot)
        self._take_open_windows(apps)
        deadline = time.monotonic() + SECONDS_TO_START
        while not interrupted():
            now = {window["id"]: window for window in self._windows.list()}
            for name, app in apps.items():
                self._assign_new_windows(app, [window for window in now.values() if window["app"] == name])
                self._start_what_is_missing(name, app)
            for spot in spots:
                self._put(spot, now.get(spot.window))
            if all(map(_settled, spots)) or time.monotonic() > deadline:
                break
            time.sleep(LOOK_EVERY_SECONDS)
        for spot in spots:
            if spot.window:
                self._windows.raise_window(spot.window)
        return list(dict.fromkeys(spot.place["app"] for spot in spots if not spot.window))

    def _take_open_windows(self, apps: dict[str, _Opened]) -> None:
        for window in self._windows.list():
            app = apps.get(window["app"])
            if app is None:
                continue
            free = [spot for spot in app.spots if not spot.window]
            if not free:
                app.left_alone.add(window["id"])
                continue
            nearest = min(free, key=lambda spot: _distance(window, spot.place))
            nearest.window, nearest.was_open = window["id"], True

    @staticmethod
    def _assign_new_windows(app: _Opened, windows: list[Window]) -> None:
        present = {window["id"] for window in windows}
        for spot in app.spots:
            if spot.window not in present:
                spot.window, spot.attempts, spot.right_since = "", 0, None
        taken = app.left_alone | {spot.window for spot in app.spots}
        new = (window["id"] for window in windows if window["id"] not in taken)
        free = (spot for spot in app.spots if not spot.window)
        for spot, window_id in zip(free, new, strict=False):
            spot.window = window_id

    @staticmethod
    def _start_what_is_missing(name: str, app: _Opened) -> None:
        missing = sum(not spot.window for spot in app.spots)
        opened = sum(not spot.was_open and bool(spot.window) for spot in app.spots)
        if missing and app.starts == opened:
            log.info("start: %s", name)
            start(_startable(name))
            app.starts += 1

    def _put(self, spot: _Spot, window: Window | None) -> None:
        if window is None:
            return
        if _is_right(window, spot.place):
            spot.right_since = spot.right_since or time.monotonic()
        elif spot.attempts < MOST_ATTEMPTS:
            spot.attempts += 1
            spot.right_since = None
            self._windows.place(window["id"], spot.place)


def _settled(spot: _Spot) -> bool:
    if not spot.window:
        return False
    if spot.right_since is None:
        return spot.was_open and spot.attempts >= MOST_ATTEMPTS
    return spot.was_open or time.monotonic() - spot.right_since >= SECONDS_TO_STAY_PUT


def _is_right(window: Window, place: Place) -> bool:
    states = ("maximized", "fullscreen")
    if window["minimized"] or any(window[state] != place[state] for state in states):
        return False
    if window["screen"] != place["screen"]:
        return False
    filled = any(place[state] for state in states)
    return filled or all(abs(window[side] - place[side]) <= PIXELS_OFF for side in _GEOMETRY)


def _distance(window: Window, place: Place) -> float:
    elsewhere = window["screen"] != place["screen"]
    return 100_000 * elsewhere + abs(window["x"] - place["x"]) + abs(window["y"] - place["y"])


def _startable(name: str) -> str:
    found = find_apps(name)
    exact = (app.id for _, app in found if name in (app.id, app.wm_class))
    return next(exact, found[0][1].id if found else name)
