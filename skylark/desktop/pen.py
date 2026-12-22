import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager, suppress
from typing import TYPE_CHECKING, Any

from skylark.desktop.errors import DeskError
from skylark.desktop.screens import Monitor, Screens
from skylark.i18n import tr

if TYPE_CHECKING:
    from skylark.desktop.overlay import OverlayClient

SECONDS_TO_REDRAW = 0.05
_POINTS = (("x", "y"), ("x1", "y1"), ("x2", "y2"))
_LENGTHS = ("w", "h", "r")

Item = dict[str, Any]


class Pen:
    def __init__(self, screens: Screens, new_overlay: "Callable[[], OverlayClient] | None") -> None:
        self._screens = screens
        self._new_overlay = new_overlay
        self._overlay: OverlayClient | None = None
        self._starting = threading.Lock()

    def overlay(self) -> "OverlayClient | None":
        with self._starting:
            if self._overlay is None and self._new_overlay:
                self._overlay = self._new_overlay()
            return self._overlay

    def draw(self, items: list[Item], seconds: float = 8, replace: bool = True) -> dict:
        overlay = self.overlay()
        if overlay is None:
            raise DeskError(tr("the overlay is not available"))
        return overlay.show([self._placed(item) for item in items], seconds=seconds, replace=replace)

    def clear(self) -> dict:
        overlay = self.overlay()
        return overlay.clear() if overlay else {"ok": True}

    @contextmanager
    def status_hidden(self) -> Iterator[None]:
        if self._veil(True):
            time.sleep(SECONDS_TO_REDRAW)
        try:
            yield
        finally:
            self._veil(False)

    def close(self) -> None:
        if self._overlay is not None:
            with suppress(Exception):
                self._overlay.close()

    def _veil(self, on: bool) -> bool:
        overlay = self._overlay
        return bool(overlay and overlay.alive and overlay.request({"op": "veil", "on": on}).get("hidden"))

    def _placed(self, item: Item) -> Item:
        if item.get("monitor") is None and item.get("x") is None and item.get("type") == "text":
            return {**item, "screen": self._screens.name_under_the_mouse()}
        monitor = self._screens.monitor(item.get("monitor"))
        placed = {key: value for key, value in item.items() if key != "monitor"}
        if placed.get("type") == "svg":
            placed = _over_the_whole_monitor(placed, monitor)
        for across, down in _POINTS:
            if placed.get(across) is not None and placed.get(down) is not None:
                placed[across], placed[down] = monitor.to_global(placed[across], placed[down])
        for length in _LENGTHS:
            if placed.get(length) is not None:
                placed[length] = float(placed[length]) / monitor.scale
        return {**placed, "screen": monitor.name}


def _over_the_whole_monitor(item: Item, monitor: Monitor) -> Item:
    whole = {"x": 0, "y": 0, "w": monitor.w * monitor.scale, "h": monitor.h * monitor.scale}
    box = {key: default if item.get(key) is None else item[key] for key, default in whole.items()}
    return {**item, **box, "view": [box["w"], box["h"]]}
