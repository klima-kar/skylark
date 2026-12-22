"""Is Ctrl held right now? Asked once per press, from the keyboards' key state (EVIOCGKEY).

Solaar cannot see modifiers on Wayland, so the daemon reads the state itself from the keyboard
devices it may open. Many systems let no program do that: then the mouse button only dictates, and
the assistant has its own shortcuts (shortcuts.py). Nothing is read continuously: one query of the
current state at the moments that matter.
"""

from __future__ import annotations

import logging
import select
import threading
import time

from evdev import InputDevice, ecodes as e, list_devices

log = logging.getLogger("dyktafon.keys")

CTRL = {e.KEY_LEFTCTRL, e.KEY_RIGHTCTRL}
MODIFIERS = {
    e.KEY_LEFTCTRL: "ctrl", e.KEY_RIGHTCTRL: "ctrl",
    e.KEY_LEFTSHIFT: "shift", e.KEY_RIGHTSHIFT: "shift",
    e.KEY_LEFTALT: "alt", e.KEY_RIGHTALT: "alt",
    e.KEY_LEFTMETA: "meta", e.KEY_RIGHTMETA: "meta",
}
_devices: list[InputDevice] = []
_scanned = 0.0
_warned = False


def _keyboards() -> list[InputDevice]:
    """Readable devices with Ctrl keys, kept open (an open device answers EVIOCGKEY in
    microseconds). ``refresh()`` rescans them; the daemon calls it in the background."""
    if _devices and _scanned:
        return _devices
    return refresh()


def refresh() -> list[InputDevice]:
    """Rescan /dev/input (~100 ms): hotplugged or unplugged keyboards."""
    global _devices, _scanned, _warned
    for dev in _devices:
        try:
            dev.close()
        except OSError:
            pass
    found = []
    for path in list_devices():
        try:
            dev = InputDevice(path)
        except OSError:
            continue
        if not dev.name.startswith("dyktafon-") and e.KEY_LEFTCTRL in dev.capabilities().get(e.EV_KEY, []):
            found.append(dev)
        else:
            dev.close()
    _devices, _scanned = found, time.monotonic()
    if not found and not _warned:
        _warned = True
        log.warning("no readable keyboard: Ctrl + button cannot be detected")
    return found


def held() -> set[str]:
    """Modifiers held on any keyboard now: a subset of {"ctrl", "shift", "alt", "meta"}."""
    global _scanned
    out: set[str] = set()
    for dev in _keyboards():
        try:
            out |= {MODIFIERS[k] for k in dev.active_keys() if k in MODIFIERS}
        except OSError:
            _scanned = 0.0  # unplugged: rescan next time
    return out


def readable() -> bool:
    return bool(_keyboards())


def ctrl_held() -> bool:
    return "ctrl" in held()


class EscWatch:
    """Esc pressed twice while the assistant works or speaks = stop.

    The keyboards are read only then, and nothing but Esc is looked at.
    """

    def __init__(self, active, fire, gap_s: float = 0.6) -> None:
        self._active, self._fire, self._gap = active, fire, gap_s
        threading.Thread(target=self._run, daemon=True, name="esc").start()

    def _run(self) -> None:
        while True:
            if not self._active():
                time.sleep(0.4)
                continue
            devices = []
            for dev in list(_keyboards()):
                try:
                    devices.append(InputDevice(dev.path))
                except OSError:
                    pass
            if not devices:
                time.sleep(2)
                continue
            try:
                self._watch({d.fd: d for d in devices})
            except (OSError, ValueError) as ex:  # unplugged
                log.info("esc: %s", ex)
                time.sleep(1)
            finally:
                for d in devices:
                    d.close()

    def _watch(self, devices: dict[int, InputDevice]) -> None:
        last = 0.0
        while self._active():
            for fd in select.select(list(devices), [], [], 0.4)[0]:
                for ev in devices[fd].read():
                    if ev.type != e.EV_KEY or ev.value != 1:
                        continue
                    now = time.monotonic()
                    if ev.code == e.KEY_ESC and now - last < self._gap:
                        self._fire()
                        last = 0.0
                    else:
                        last = now if ev.code == e.KEY_ESC else 0.0
