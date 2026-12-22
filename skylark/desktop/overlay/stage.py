import logging
from collections.abc import Iterable

from PyQt6.QtCore import QObject, QRectF, QTimer
from PyQt6.QtGui import QScreen
from PyQt6.QtWidgets import QApplication

from skylark.desktop.overlay.geometry import Screens
from skylark.desktop.overlay.scene import Scene
from skylark.desktop.overlay.window import OverlayWindow

log = logging.getLogger("skylark.overlay")


class Stage(QObject):
    def __init__(self, application: QApplication, wanted: list[str], scene: Scene) -> None:
        super().__init__()
        self._wanted, self._scene = wanted, scene
        self._windows: dict[str, OverlayWindow] = {}
        application.screenAdded.connect(self._follow_screens)
        application.screenRemoved.connect(self._follow_screens_once_removed)
        self._follow_screens()

    @property
    def screens(self) -> Screens:
        return Screens({name: window.area for name, window in self._windows.items()})

    def repaint(self, areas: Iterable[QRectF]) -> None:
        for area in areas:
            for window in self._windows.values():
                window.repaint_area(area)

    def update_visibility(self) -> None:
        for window in self._windows.values():
            needed = self._scene.visible_on(window.area)
            if needed and not window.isVisible():
                window.appear()
            elif not needed and window.isVisible():
                window.hide()

    def _follow_screens_once_removed(self) -> None:
        QTimer.singleShot(0, self._follow_screens)

    def _follow_screens(self) -> None:
        screens = self._screens_to_cover()
        previous, self._windows = self._windows, {}
        for name, screen in screens.items():
            window = previous.get(name)
            if window is not None and window.on_screen is screen:
                self._windows[name] = previous.pop(name)
            else:
                self._windows[name] = OverlayWindow(screen, self._scene.paint)
        for window in previous.values():
            window.deleteLater()
        self.update_visibility()

    def _screens_to_cover(self) -> dict[str, QScreen]:
        present = {screen.name(): screen for screen in QApplication.screens()}
        if not self._wanted or not present:
            return present
        wanted = {name: present[name] for name in self._wanted if name in present}
        if wanted:
            return wanted
        primary = QApplication.primaryScreen() or next(iter(present.values()))
        log.warning("none of %s found among %s, using %s", self._wanted, list(present), primary.name())
        return {primary.name(): primary}
