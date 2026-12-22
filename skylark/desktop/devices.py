import logging
import time
from collections.abc import Mapping

from evdev import AbsInfo, UInput, ecodes

from skylark.desktop.background import in_background
from skylark.desktop.errors import DeskError
from skylark.desktop.screens import Bounds
from skylark.i18n import tr

log = logging.getLogger("skylark.devices")

CREATION_CHECKS, CREATION_PAUSE = 40, 0.1
LAST_KEY = 248

Event = tuple[int, int, int]


class VirtualDevice:
    def __init__(self, name: str, capabilities: Mapping[int, list]) -> None:
        self._name = name
        self._capabilities = dict(capabilities)
        self._device: UInput | None = None
        in_background(name, self._create)

    def send(self, *events: Event) -> None:
        device = self._ready()
        for event in events:
            device.write(*event)
        device.syn()

    def close(self) -> None:
        if self._device is not None:
            self._device.close()

    def _create(self) -> None:
        self._device = UInput(self._capabilities, name=self._name)

    def _ready(self) -> UInput:
        for _ in range(CREATION_CHECKS):
            if self._device is not None:
                return self._device
            time.sleep(CREATION_PAUSE)
        raise DeskError(tr("no uinput devices"))


def virtual_mouse(desktop: Bounds) -> VirtualDevice:
    horizontal = AbsInfo(0, desktop.left, desktop.right - 1, 0, 0, 0)
    vertical = AbsInfo(0, desktop.top, desktop.bottom - 1, 0, 0, 0)
    return VirtualDevice(
        "skylark-pointer",
        {
            ecodes.EV_KEY: [ecodes.BTN_LEFT, ecodes.BTN_RIGHT, ecodes.BTN_MIDDLE],
            ecodes.EV_REL: [ecodes.REL_WHEEL, ecodes.REL_HWHEEL],
            ecodes.EV_ABS: [(ecodes.ABS_X, horizontal), (ecodes.ABS_Y, vertical)],
        },
    )


def virtual_keyboard() -> VirtualDevice:
    return VirtualDevice("skylark-keys", {ecodes.EV_KEY: list(range(1, LAST_KEY + 1))})
