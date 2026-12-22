from collections.abc import Iterable

from PyQt6.QtCore import QObject, QRectF, QTimer
from PyQt6.QtWidgets import QApplication

from skylark.desktop.overlay.geometry import Screens
from skylark.desktop.overlay.scene import Scene
from skylark.desktop.overlay.window import OverlayWindow


class Stage(QObject):
    def __init__(self, application: QApplication, scene: Scene) -> None:
        super().__init__()
        self._scene = scene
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
        previous, self._windows = self._windows, {}
        for screen in QApplication.screens():
            name = screen.name()
            window = previous.get(name)
            if window is not None and window.on_screen is screen:
                self._windows[name] = previous.pop(name)
            else:
                self._windows[name] = OverlayWindow(screen, self._scene.paint)
        for window in previous.values():
            window.deleteLater()
        self.update_visibility()
