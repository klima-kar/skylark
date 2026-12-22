import logging
from dataclasses import dataclass, replace
from typing import NamedTuple

from PyQt6.QtDBus import QDBusConnection, QDBusMessage
from PyQt6.QtGui import QGuiApplication

from skylark.config import Config
from skylark.desktop.errors import DeskError
from skylark.desktop.kwin import KWin
from skylark.i18n import tr

log = logging.getLogger("skylark.screens")

LONGEST_EDGE_MODELS_SEE_UNSCALED = 1568
_ALIASES = {1: ("main",), 2: ("left", "right"), 3: ("left", "middle", "right")}


@dataclass(frozen=True)
class Monitor:
    alias: str
    name: str
    x: int
    y: int
    w: int
    h: int

    def __str__(self) -> str:
        return f"{self.alias}={self.name} {self.w}x{self.h}+{self.x}+{self.y}"

    @property
    def scale(self) -> float:
        return min(1.0, LONGEST_EDGE_MODELS_SEE_UNSCALED / self.w)

    @property
    def image_size(self) -> tuple[int, int]:
        return round(self.w * self.scale), round(self.h * self.scale)

    def contains(self, x: float, y: float) -> bool:
        return self.x <= x < self.x + self.w and self.y <= y < self.y + self.h

    def to_image(self, x: float, y: float) -> tuple[int, int]:
        return round((x - self.x) * self.scale), round((y - self.y) * self.scale)

    def to_global(self, x: float, y: float) -> tuple[float, float]:
        inside_x = min(max(float(x), 0), self.w * self.scale - 1)
        inside_y = min(max(float(y), 0), self.h * self.scale - 1)
        return self.x + inside_x / self.scale, self.y + inside_y / self.scale


class Spot(NamedTuple):
    monitor: Monitor
    x: int
    y: int


class Bounds(NamedTuple):
    left: int
    top: int
    right: int
    bottom: int


class Screens:
    def __init__(self, config: Config, kwin: KWin) -> None:
        self._config = config
        self._kwin = kwin
        self.monitors: dict[str, Monitor] = {}
        self.desktop = Bounds(0, 0, 1, 1)
        self._connected: list[Monitor] = []
        self.read()
        if application := QGuiApplication.instance():
            for changed in (
                application.screenAdded,
                application.screenRemoved,
                application.primaryScreenChanged,
            ):
                changed.connect(lambda *_: self.read())

    def read(self) -> None:
        self._connected = connected = _connected_monitors()
        shared = [monitor for monitor in connected if monitor.name in self._config.desk_screens]
        if self._config.desk_screens and connected and not shared:
            log.warning("none of desk_screens %s is connected: using all", self._config.desk_screens)
        self.monitors = with_aliases(shared or connected)
        if connected:
            self.desktop = _bounds(connected)
        log.info("monitors: %s", ", ".join(map(str, self.monitors.values())))

    def monitor(self, name: str | None) -> Monitor:
        wanted = (name or "").strip()
        if not wanted:
            return self.current()
        for monitor in self.monitors.values():
            if wanted in (monitor.alias, monitor.name):
                return monitor
        raise DeskError(f"unknown monitor {wanted!r}: there are {', '.join(self.monitors)}")

    def by_output(self, output: str) -> Monitor | None:
        return next((monitor for monitor in self.monitors.values() if monitor.name == output), None)

    def current(self) -> Monitor:
        if spot := self.cursor_spot():
            return spot.monitor
        if not self.monitors:
            raise DeskError(tr("no monitors"))
        return next(iter(self.monitors.values()))

    def name_under_the_mouse(self) -> str:
        position = self.cursor()
        for monitor in self._connected:
            if position and monitor.contains(*position):
                return monitor.name
        return self.current().name

    def cursor(self) -> tuple[int, int] | None:
        return self._kwin.cursor()

    def cursor_spot(self) -> Spot | None:
        position = self.cursor()
        return self.spot(*position) if position else None

    def spot(self, x: float, y: float) -> Spot | None:
        for monitor in self.monitors.values():
            if monitor.contains(x, y):
                return Spot(monitor, *monitor.to_image(x, y))
        return None

    def described(self) -> list[dict]:
        return [
            {
                "alias": alias,
                "name": monitor.name,
                "width": monitor.image_size[0],
                "height": monitor.image_size[1],
            }
            for alias, monitor in self.monitors.items()
        ]

    def described_cursor(self) -> dict:
        nowhere = {"monitor": None, "x": None, "y": None}
        position = self.cursor()
        if position is None:
            return {**nowhere, "note": "the pointer's position is unknown"}
        spot = self.spot(*position)
        if spot is None:
            return {**nowhere, "note": "the pointer is on a screen the user keeps private (desk_screens)"}
        return {"monitor": spot.monitor.alias, "x": spot.x, "y": spot.y}


def locked() -> bool:
    service = "org.freedesktop.ScreenSaver"
    message = QDBusMessage.createMethodCall(service, "/ScreenSaver", service, "GetActive")
    reply = QDBusConnection.sessionBus().call(message, timeout=500).arguments()
    return bool(reply and reply[0] is True)


def with_aliases(monitors: list[Monitor]) -> dict[str, Monitor]:
    across = sorted(monitors, key=lambda monitor: (monitor.x, monitor.y))
    down = sorted(monitors, key=lambda monitor: (monitor.y, monitor.x))
    one_above_the_other = len(monitors) == 2 and down[0].y + down[0].h <= down[1].y
    if one_above_the_other:
        return _named(("top", "bottom"), down)
    numbered = tuple(f"screen{number}" for number in range(1, len(monitors) + 1))
    return _named(_ALIASES.get(len(monitors), numbered), across)


def _named(aliases: tuple[str, ...], monitors: list[Monitor]) -> dict[str, Monitor]:
    return {alias: replace(monitor, alias=alias) for alias, monitor in zip(aliases, monitors, strict=True)}


def _connected_monitors() -> list[Monitor]:
    application = QGuiApplication.instance()
    screens = application.screens() if application else []
    boxes = [(screen.name(), screen.geometry()) for screen in screens]
    return [Monitor("", name, box.x(), box.y(), box.width(), box.height()) for name, box in boxes]


def _bounds(monitors: list[Monitor]) -> Bounds:
    return Bounds(
        left=min(monitor.x for monitor in monitors),
        top=min(monitor.y for monitor in monitors),
        right=max(monitor.x + monitor.w for monitor in monitors),
        bottom=max(monitor.y + monitor.h for monitor in monitors),
    )
