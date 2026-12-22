import logging
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, replace

from skylark.desktop.overlay import OverlayClient
from skylark.desktop.overlay.protocol import HUD_TAG, Message

log = logging.getLogger("skylark.hud")

COLORS = {
    "listen_new": "#2dd4bf",
    "listen_continue": "#3daee9",
    "work": "#a78bfa",
    "ok": "#22c55e",
    "stop": "#ff8a3c",
}
PAUSE_AFTER_FAILURE_SECONDS = 0.5


@dataclass(frozen=True)
class _State:
    pill: Message | None
    seconds: float = 0
    on_screen_with_mouse: bool = False


class Hud:
    def __init__(
        self,
        overlay: Callable[[], OverlayClient | None],
        screen_with_mouse: Callable[[], str],
        enabled: Callable[[], bool] = lambda: True,
    ) -> None:
        self._overlay, self._screen_with_mouse, self._enabled = overlay, screen_with_mouse, enabled
        self._changed = threading.Condition()
        self._newest: _State | None = None
        self._screen = ""
        self.shown = ""
        threading.Thread(target=self._run, daemon=True, name="hud").start()

    def show(
        self,
        text: str,
        sub: str = "",
        kind: str = "work",
        busy: bool = True,
        seconds: float = 0,
        live: bool = False,
        here: bool = False,
    ) -> None:
        if not self._enabled():
            return
        self.shown = text
        pill = {"type": "status", "text": text, "sub": sub, "busy": busy, "live": live, "color": COLORS[kind]}
        self._put(_State(pill, seconds, on_screen_with_mouse=here))

    def hide(self) -> None:
        self.shown = ""
        self._put(_State(pill=None))

    def _put(self, state: _State) -> None:
        with self._changed:
            skipped = self._newest
            if skipped and skipped.on_screen_with_mouse:
                state = replace(state, on_screen_with_mouse=True)
            self._newest = state
            self._changed.notify()

    def _take(self) -> _State:
        with self._changed:
            while self._newest is None:
                self._changed.wait()
            state, self._newest = self._newest, None
            return state

    def _run(self) -> None:
        while True:
            state = self._take()
            try:
                self._display(state)
            except Exception as error:
                log.warning("the pill failed: %s", error)
                time.sleep(PAUSE_AFTER_FAILURE_SECONDS)

    def _display(self, state: _State) -> None:
        overlay = self._overlay()
        if overlay is None:
            return
        if state.pill is None:
            overlay.clear(HUD_TAG)
            return
        if state.on_screen_with_mouse or not self._screen:
            self._screen = self._screen_with_mouse()
        reply = overlay.show([{**state.pill, "screen": self._screen}], seconds=state.seconds, tag=HUD_TAG)
        if not reply.get("ok"):
            log.warning("the overlay refused the pill: %s", reply.get("error"))
