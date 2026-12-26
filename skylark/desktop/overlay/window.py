import logging
import time
from collections.abc import Callable

from PyQt6.QtCore import QRectF, Qt
from PyQt6.QtGui import QPainter, QPaintEvent, QRegion, QScreen
from PyQt6.QtWidgets import QWidget

log = logging.getLogger("skylark.overlay")

PAINT_MARGIN = 2
ABOVE_FULLSCREEN_WINDOWS = 3
NO_KEYBOARD_FOCUS = 0
COVERS_PANELS = -1
LAYER_SHELL_PROPERTIES = {
    "layer": ABOVE_FULLSCREEN_WINDOWS,
    "keyboardInteractivity": NO_KEYBOARD_FOCUS,
    "exclusionZone": COVERS_PANELS,
}

Paint = Callable[[QPainter, QRectF, float, QRegion], None]


class OverlayWindow(QWidget):
    def __init__(self, screen: QScreen, paint: Paint) -> None:
        super().__init__(
            None,
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.WindowTransparentForInput
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowDoesNotAcceptFocus,
        )
        self.on_screen, self._paint = screen, paint
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setWindowTitle("skylark overlay")
        screen.geometryChanged.connect(self._follow_screen)
        self._create_layer_surface_while_still_empty()

    def appear(self) -> None:
        self._cover_screen()
        self.winId()
        self._configure_layer_surface()
        self.show()
        self._configure_layer_surface()
        self._cover_screen()

    def repaint_area(self, area: QRectF) -> None:
        if self.isVisible() and area.intersects(self.area):
            margin = PAINT_MARGIN
            local = area.translated(-self.area.topLeft()).toAlignedRect()
            self.update(local.adjusted(-margin, -margin, margin, margin))

    def paintEvent(self, event: QPaintEvent) -> None:
        painter = QPainter(self)
        painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_Source)
        painter.fillRect(event.rect(), Qt.GlobalColor.transparent)
        painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)
        painter.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.TextAntialiasing)
        painter.translate(-self.area.topLeft())
        dirty = event.region().translated(self.area.topLeft().toPoint())
        self._paint(painter, self.area, time.monotonic(), dirty)
        painter.end()

    def _create_layer_surface_while_still_empty(self) -> None:
        self.appear()
        self.hide()

    def _cover_screen(self) -> None:
        geometry = self.on_screen.geometry()
        self.setScreen(self.on_screen)
        self.setGeometry(geometry)
        self.area = QRectF(geometry)

    def _follow_screen(self) -> None:
        self._cover_screen()
        self.update()

    def _configure_layer_surface(self) -> None:
        window = self.windowHandle()
        if window is None:
            return
        window.setProperty("_q_showWithoutActivating", True)
        for child in window.children():
            if child.metaObject().className() == "LayerShellQt::Window":
                refused = [
                    name
                    for name, value in LAYER_SHELL_PROPERTIES.items()
                    if not child.setProperty(name, value)
                ]
                if refused:
                    log.warning("%s: layer shell refused %s", self.on_screen.name(), refused)
