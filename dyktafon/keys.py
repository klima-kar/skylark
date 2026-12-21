"""Is Ctrl held right now? Asked once per press, from the keyboards' key state (EVIOCGKEY).

Solaar cannot see modifiers on Wayland, so the daemon reads the state itself from the keyboard
devices it may open (the BlackWidow is readable through the plugdev group). Nothing is read
continuously: one query of the current state at the moments that matter.
"""

from __future__ import annotations

import logging
import time

from evdev import InputDevice, ecodes as e, list_devices

log = logging.getLogger("dyktafon.keys")

CTRL = {e.KEY_LEFTCTRL, e.KEY_RIGHTCTRL}
MODIFIERS = {
    e.KEY_LEFTCTRL: "ctrl", e.KEY_RIGHTCTRL: "ctrl",
    e.KEY_LEFTSHIFT: "shift", e.KEY_RIGHTSHIFT: "shift",
    e.KEY_LEFTALT: "alt", e.KEY_RIGHTALT: "alt",
}
_devices: list[InputDevice] = []
_scanned = 0.0


def _keyboards() -> list[InputDevice]:
    """Readable devices with Ctrl keys, kept open (an open device answers EVIOCGKEY in
    microseconds). ``refresh()`` rescans them; the daemon calls it in the background."""
    if _devices and _scanned:
        return _devices
    return refresh()


def refresh() -> list[InputDevice]:
    """Rescan /dev/input (~100 ms): hotplugged or unplugged keyboards."""
    global _devices, _scanned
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
        if dev.name != "dyktafon-keyboard" and e.KEY_LEFTCTRL in dev.capabilities().get(e.EV_KEY, []):
            found.append(dev)
        else:
            dev.close()
    _devices, _scanned = found, time.monotonic()
    if not found:
        log.warning("no readable keyboard: Ctrl + button cannot be detected")
    return found


def held() -> set[str]:
    """Modifiers held on any keyboard now: a subset of {"ctrl", "shift", "alt"}."""
    global _scanned
    out: set[str] = set()
    for dev in _keyboards():
        try:
            out |= {MODIFIERS[k] for k in dev.active_keys() if k in MODIFIERS}
        except OSError:
            _scanned = 0.0  # unplugged: rescan next time
    return out


def ctrl_held() -> bool:
    return "ctrl" in held()
