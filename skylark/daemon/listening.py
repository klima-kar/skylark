from collections.abc import Callable
from functools import partial

from skylark.config import Config
from skylark.daemon.session import ScreenAtCommand, Session
from skylark.desktop.desk import Desk
from skylark.desktop.hud import Hud
from skylark.i18n import tr


class Listening:
    def __init__(self, settings: Config, desk: Desk, hud: Hud) -> None:
        self._settings = settings
        self._desk = desk
        self._hud = hud

    def begin(self, session: Session, still_recorded: Callable[[Session], bool]) -> None:
        show = partial(self._show, session, still_recorded)
        if session.screen:
            show()
        elif self._settings.screen_share:
            session.screen = ScreenAtCommand(partial(self._desk.screenshot, "cursor"), then=show)
        else:
            show()

    def end(self) -> None:
        self._hud.hide()

    def _show(self, session: Session, still_recorded: Callable[[Session], bool]) -> None:
        if still_recorded(session) and not session.texts:
            self._hud.show(tr("Listening…"), kind=f"listen_{session.mode}", here=True)
