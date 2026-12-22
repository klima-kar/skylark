import logging
import os
import select
import threading
import time
from collections.abc import Callable
from contextlib import suppress

from evdev import InputDevice, ecodes, list_devices

log = logging.getLogger("skylark.keys")

_MODIFIERS = {
    ecodes.KEY_LEFTCTRL: "ctrl",
    ecodes.KEY_RIGHTCTRL: "ctrl",
    ecodes.KEY_LEFTSHIFT: "shift",
    ecodes.KEY_RIGHTSHIFT: "shift",
    ecodes.KEY_LEFTALT: "alt",
    ecodes.KEY_RIGHTALT: "alt",
    ecodes.KEY_LEFTMETA: "meta",
    ecodes.KEY_RIGHTMETA: "meta",
}
_OWN_DEVICES = "skylark-"
_KEY_UP, _KEY_DOWN = 0, 1
_POLL_SECONDS = 0.4
_SECONDS_WITHOUT_KEYBOARDS = 2
_SECONDS_AFTER_UNPLUGGING = 1


class Keyboards:
    def __init__(self) -> None:
        self._open: list[InputDevice] = []
        self._one_was_unplugged = False
        self._warned = False
        self._lock = threading.RLock()

    def held(self) -> set[str]:
        modifiers: set[str] = set()
        with self._lock:
            for keyboard in self._devices():
                try:
                    modifiers |= {_MODIFIERS[key] for key in _held_on(keyboard)}
                except OSError:
                    self._one_was_unplugged = True
        return modifiers

    def can_lift(self) -> bool:
        with self._lock:
            return all(os.access(keyboard.path, os.W_OK) for keyboard in self._devices())

    def lift(self) -> bool:
        with self._lock:
            try:
                for keyboard in self._devices():
                    if keys := _held_on(keyboard):
                        _release_for_everyone_else(keyboard, keys)
            except OSError as error:
                log.warning("the held modifiers cannot be lifted: %s", error)
                return False
        return True

    def readable(self) -> bool:
        return bool(self._devices())

    def paths(self) -> list[str]:
        return [keyboard.path for keyboard in self._devices()]

    def refresh(self) -> None:
        with self._lock:
            before = self._open
            self._open = [device for path in list_devices() if (device := _opened_keyboard(path))]
            self._one_was_unplugged = False
            _close(before)
        if not self._open and not self._warned:
            self._warned = True
            log.warning("no readable keyboard: Ctrl + button cannot be detected")

    def _devices(self) -> list[InputDevice]:
        if not self._open or self._one_was_unplugged:
            self.refresh()
        return self._open


_keyboards = Keyboards()
held = _keyboards.held
readable = _keyboards.readable
can_lift = _keyboards.can_lift
lift = _keyboards.lift
refresh = _keyboards.refresh


class EscWatch:
    def __init__(self, active: Callable[[], bool], fire: Callable[[], object], gap_s: float = 0.6) -> None:
        self._active = active
        self._fire = fire
        self._gap = gap_s
        threading.Thread(target=self._run, daemon=True, name="esc").start()

    def _run(self) -> None:
        while True:
            time.sleep(self._watch_while_active() if self._active() else _POLL_SECONDS)

    def _watch_while_active(self) -> float:
        devices = _opened(_keyboards.paths())
        if not devices:
            return _SECONDS_WITHOUT_KEYBOARDS
        try:
            self._watch({device.fd: device for device in devices})
        except (OSError, ValueError) as error:
            log.info("esc: %s", error)
            return _SECONDS_AFTER_UNPLUGGING
        finally:
            _close(devices)
        return 0

    def _watch(self, devices: dict[int, InputDevice]) -> None:
        presses = DoubleEsc(self._gap)
        while self._active():
            for ready in select.select(list(devices), [], [], _POLL_SECONDS)[0]:
                for event in devices[ready].read():
                    is_press = event.type == ecodes.EV_KEY and event.value == _KEY_DOWN
                    if is_press and presses.completed_by(event.code, time.monotonic()):
                        self._fire()


class DoubleEsc:
    def __init__(self, gap: float) -> None:
        self._gap = gap
        self._last_esc = float("-inf")

    def completed_by(self, key: int, now: float) -> bool:
        is_esc = key == ecodes.KEY_ESC
        completed = is_esc and now - self._last_esc < self._gap
        self._last_esc = now if is_esc and not completed else float("-inf")
        return completed


def _held_on(keyboard: InputDevice) -> list[int]:
    return [key for key in keyboard.active_keys() if key in _MODIFIERS]


def _release_for_everyone_else(keyboard: InputDevice, keys: list[int]) -> None:
    _write(keyboard, keys, _KEY_UP)
    keyboard.grab()
    try:
        _write(keyboard, keys, _KEY_DOWN)
    finally:
        keyboard.ungrab()


def _write(keyboard: InputDevice, keys: list[int], value: int) -> None:
    for key in keys:
        keyboard.write(ecodes.EV_KEY, key, value)
    keyboard.write(ecodes.EV_SYN, ecodes.SYN_REPORT, 0)


def _opened_keyboard(path: str) -> InputDevice | None:
    try:
        device = InputDevice(path)
    except OSError:
        return None
    if _is_a_real_keyboard(device):
        return device
    device.close()
    return None


def _is_a_real_keyboard(device: InputDevice) -> bool:
    keys = device.capabilities().get(ecodes.EV_KEY, [])
    return not device.name.startswith(_OWN_DEVICES) and ecodes.KEY_LEFTCTRL in keys


def _opened(paths: list[str]) -> list[InputDevice]:
    devices = []
    for path in paths:
        with suppress(OSError):
            devices.append(InputDevice(path))
    return devices


def _close(devices: list[InputDevice]) -> None:
    for device in devices:
        with suppress(OSError):
            device.close()
