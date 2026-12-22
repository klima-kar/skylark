import threading
from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from skylark.background import in_background
from skylark.config import Config
from skylark.desktop import screens
from skylark.desktop.confirmation import Confirmation, Say
from skylark.desktop.devices import virtual_keyboard, virtual_mouse
from skylark.desktop.errors import DeskError
from skylark.desktop.keyboard import Keyboard
from skylark.desktop.kwin import KWin
from skylark.desktop.layout import Layout, Place
from skylark.desktop.pages import Pages
from skylark.desktop.pen import Pen
from skylark.desktop.pointer import Pointer
from skylark.desktop.screens import Monitor, Screens, Spot
from skylark.desktop.screenshots import Screenshots
from skylark.desktop.web import Web
from skylark.desktop.window_control import WindowControl
from skylark.desktop.windows import Window, Windows

if TYPE_CHECKING:
    from skylark.desktop.overlay import OverlayClient

__all__ = ["Desk", "DeskError"]


class Desk:
    def __init__(
        self,
        config: Config,
        say: Say = lambda _text, _wait: None,
        overlay_factory: "Callable[[], OverlayClient] | None" = None,
    ) -> None:
        kwin = KWin()
        self.windows = Windows(kwin)
        self._layout = Layout(self.windows)
        self._screens = Screens(config, kwin)
        self._pen = Pen(self._screens, overlay_factory)
        self._screenshots = Screenshots(self._screens, self._pen)
        self._confirmation = Confirmation(config, self._pen, say)
        self._web = Web(config, self.windows)
        self._window_control = WindowControl(config, self._screens, self.windows, self._web)
        self._mouse, self._keys = virtual_mouse(self._screens.desktop), virtual_keyboard()
        hands_lock = threading.Lock()
        self._pointer = Pointer(self._screens, self._pen, self._mouse, hands_lock)
        self._keyboard = Keyboard(self._keys, hands_lock)
        if overlay_factory:
            in_background("overlay", self._pen.overlay)
        if config.browser_history:
            in_background("pages", self.pages.all)

    @property
    def monitors(self) -> dict[str, Monitor]:
        return self._screens.monitors

    @property
    def pages(self) -> Pages:
        return self._web.pages

    @property
    def confirm_pending(self) -> bool:
        return self._confirmation.pending

    @staticmethod
    def locked() -> bool:
        return screens.locked()

    def read_screens(self) -> None:
        self._screens.read()

    def monitor(self, name: str | None) -> Monitor:
        return self._screens.monitor(name)

    def current_monitor(self) -> Monitor:
        return self._screens.current()

    def screen_under_the_mouse(self) -> str:
        return self._screens.name_under_the_mouse()

    def monitor_list(self) -> dict:
        return {"ok": True, "monitors": self._screens.described()}

    def spot(self, x: float, y: float) -> Spot | None:
        return self._screens.spot(x, y)

    def cursor(self) -> dict:
        return {"ok": True, **self._screens.described_cursor()}

    def cursor_global(self) -> tuple[int, int] | None:
        return self._screens.cursor()

    def screenshot(self, which: str = "cursor", captured: Callable[[], None] = lambda: None) -> dict:
        return self._screenshots.take(which, captured)

    def overlay(self) -> "OverlayClient | None":
        return self._pen.overlay()

    def draw(self, items: list[dict[str, Any]], seconds: float = 8, replace: bool = True) -> dict:
        return self._pen.draw(items, seconds, replace)

    def clear(self) -> dict:
        return self._pen.clear()

    def pointer(
        self,
        action: str,
        monitor: str | None,
        x: float | None = None,
        y: float | None = None,
        amount: int = 3,
    ) -> dict:
        return self._pointer.act(action, monitor, x, y, amount)

    def combo(self, combo: str) -> dict:
        self._keyboard.press(combo)
        return {"ok": True}

    def open_url(self, url: str, browser: str | None = None) -> dict:
        return self._web.open(url, browser)

    def find_page(
        self, query: str, limit: int = 5, open_best: bool = False, browser: str | None = None
    ) -> dict:
        return self._web.find(query, limit, open_best, browser)

    def describe_window(self, window: Window) -> dict:
        return self._window_control.describe(window)

    def window_list(self) -> dict:
        return self._window_control.all()

    def window(self, query: str, action: str = "focus", monitor: str | None = None) -> dict:
        return self._window_control.act(query, action, monitor)

    def open_app(self, query: str, monitor: str | None = None, new: bool = False, wait: float = 8.0) -> dict:
        return self._window_control.open_app(query, monitor, new, wait)

    def layout(self) -> list[Place]:
        return self._layout.now()

    def arrange(self, places: list[Place], interrupted: Callable[[], bool]) -> list[str]:
        return self._layout.restore(places, interrupted)

    def confirm(self, question: str, timeout: float = 30, detail: str = "") -> dict:
        return self._confirmation.ask(question, timeout, detail)

    def answer(self, text: str, free: bool = False) -> bool:
        return self._confirmation.answer(text, free)

    def refuse(self) -> None:
        self._confirmation.refuse()

    def close(self) -> None:
        self._mouse.close()
        self._keys.close()
        self._pen.close()
