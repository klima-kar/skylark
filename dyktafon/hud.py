"""The status pill at the top of the screen: what the assistant heard and what it is doing now."""

from __future__ import annotations

import logging
import threading
import time

log = logging.getLogger("dyktafon.hud")

COLORS = {"listen": "#ef4444", "listen_new": "#2dd4bf", "listen_continue": "#3daee9", "work": "#a78bfa",
          "ok": "#22c55e", "stop": "#ff8a3c"}


class Hud:
    """Calls return at once; a thread of its own talks to the overlay, and only the newest state counts."""

    def __init__(self, overlay, screen_name, enabled=lambda: True) -> None:
        """``overlay()`` returns the overlay client; ``screen_name()`` the monitor with the mouse."""
        self._overlay, self._screen_name, self._enabled = overlay, screen_name, enabled
        self._cv = threading.Condition()
        self._next: dict | None = None
        self._screen = ""
        self.shown = ""
        threading.Thread(target=self._run, daemon=True, name="hud").start()

    def show(self, text: str, sub: str = "", kind: str = "work", busy: bool = True, seconds: float = 0,
             live: bool = False, here: bool = False) -> None:
        """``seconds`` 0 = until the next call; ``here`` = move to the monitor with the mouse."""
        if not self._enabled():
            return
        self.shown = text
        item = {"type": "status", "text": text, "sub": sub, "busy": busy, "live": live, "color": COLORS.get(kind, kind)}
        self._put({"item": item, "seconds": seconds, "here": here})

    def hide(self) -> None:
        self.shown = ""
        self._put({"item": None})

    def _put(self, msg: dict) -> None:
        with self._cv:
            if self._next and self._next.get("here"):
                msg["here"] = True
            self._next = msg
            self._cv.notify()

    def _run(self) -> None:
        while True:
            with self._cv:
                while self._next is None:
                    self._cv.wait()
                msg, self._next = self._next, None
            try:
                ov = self._overlay()
                if ov is None:
                    continue
                if msg["item"] is None:
                    ov.clear("hud")
                    continue
                if msg.get("here") or not self._screen:
                    self._screen = self._screen_name()
                r = ov.show([{**msg["item"], "screen": self._screen}], seconds=msg["seconds"], tag="hud")
                if not r.get("ok"):
                    log.warning("hud: %s", r.get("error"))
            except Exception as ex:  # noqa: BLE001 - only a display
                log.warning("hud: %s", ex)
                time.sleep(0.5)
