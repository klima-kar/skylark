import time
from threading import Lock

from evdev import ecodes

from skylark.desktop.background import in_background
from skylark.desktop.devices import VirtualDevice
from skylark.desktop.errors import DeskError
from skylark.desktop.pen import Pen
from skylark.desktop.screens import Monitor, Screens

BUTTONS = {
    "click": ecodes.BTN_LEFT,
    "double_click": ecodes.BTN_LEFT,
    "right_click": ecodes.BTN_RIGHT,
    "middle_click": ecodes.BTN_MIDDLE,
}
ACTIONS = (*BUTTONS, "move", "scroll")
PRESS_SECONDS, RELEASE_SECONDS = 0.015, 0.025
WHEEL_PAUSE = 0.01
MARK_SECONDS = 1.0
SECONDS_TO_REACH_THE_TARGET = 2.5
SECONDS_BETWEEN_LOOKS_AT_A_STILL_MOUSE = 0.04
SECONDS_FOR_THE_JUMP = 0.03
CLICK_TOLERANCE, SCROLL_TOLERANCE = 4, 150


class Pointer:
    def __init__(self, screens: Screens, pen: Pen, device: VirtualDevice, hands_lock: Lock) -> None:
        self._screens = screens
        self._pen = pen
        self._device = device
        self._hands_lock = hands_lock

    def act(
        self, action: str, monitor_name: str | None, x: float | None, y: float | None, amount: int
    ) -> dict:
        monitor = self._screens.monitor(monitor_name)
        if x is None or y is None:
            raise DeskError("pointer: needs x and y")
        if action not in ACTIONS:
            raise DeskError(f"unknown action: {action}")
        with self._hands_lock:
            if action in BUTTONS:
                self._mark(monitor, x, y)
            if not self._place(*monitor.to_global(x, y), action):
                error = "the user keeps moving the mouse: nothing was clicked, try again"
                return {"ok": False, "error": error}
            if action == "scroll":
                self._scroll(amount)
            elif action in BUTTONS:
                self._press(BUTTONS[action], times=2 if action == "double_click" else 1)
        return {"ok": True}

    def _mark(self, monitor: Monitor, x: float, y: float) -> None:
        mark = {"type": "cursor", "monitor": monitor.alias, "x": x, "y": y}
        in_background("mark", lambda: self._pen.draw([mark], seconds=MARK_SECONDS, replace=False))

    def _place(self, x: float, y: float, action: str) -> bool:
        scrolling = action == "scroll"
        tolerance = SCROLL_TOLERANCE if scrolling else CLICK_TOLERANCE
        deadline = time.monotonic() + SECONDS_TO_REACH_THE_TARGET
        while True:
            if not scrolling:
                self._wait_until_still(deadline)
            self._jump(round(x), round(y))
            now = self._screens.cursor()
            if now is None or max(abs(now[0] - x), abs(now[1] - y)) <= tolerance:
                return True
            if time.monotonic() >= deadline:
                return False

    def _wait_until_still(self, deadline: float) -> None:
        before = self._screens.cursor()
        while time.monotonic() < deadline:
            time.sleep(SECONDS_BETWEEN_LOOKS_AT_A_STILL_MOUSE)
            now = self._screens.cursor()
            if now == before:
                return
            before = now

    def _jump(self, x: int, y: int) -> None:
        self._device.send(*_position(x + 1, y))
        self._device.send(*_position(x, y))
        time.sleep(SECONDS_FOR_THE_JUMP)

    def _scroll(self, amount: int) -> None:
        notches = int(amount or 3)
        for _ in range(abs(notches)):
            self._device.send((ecodes.EV_REL, ecodes.REL_WHEEL, -1 if notches > 0 else 1))
            time.sleep(WHEEL_PAUSE)

    def _press(self, button: int, times: int) -> None:
        for _ in range(times):
            self._device.send((ecodes.EV_KEY, button, 1))
            time.sleep(PRESS_SECONDS)
            self._device.send((ecodes.EV_KEY, button, 0))
            time.sleep(RELEASE_SECONDS)


def _position(x: int, y: int) -> tuple[tuple[int, int, int], ...]:
    return (ecodes.EV_ABS, ecodes.ABS_X, x), (ecodes.EV_ABS, ecodes.ABS_Y, y)
