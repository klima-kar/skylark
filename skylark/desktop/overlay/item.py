from abc import ABC, abstractmethod

from PyQt6.QtCore import QRectF
from PyQt6.QtGui import QPainter

from skylark.desktop.overlay.bubble import LABEL, Bubble
from skylark.desktop.overlay.fields import Fields
from skylark.desktop.overlay.geometry import Screens, Side
from skylark.desktop.overlay.palette import MARK_COLOR

LABEL_GAP = 6


class Item(ABC):
    animated = False
    default_color = MARK_COLOR

    def __init__(self, fields: Fields, _screens: Screens) -> None:
        self.color = fields.color(self.default_color)

    @property
    @abstractmethod
    def bounds(self) -> QRectF: ...

    @property
    def animated_bounds(self) -> QRectF:
        return self.bounds

    @abstractmethod
    def paint(self, painter: QPainter, screen: QRectF, elapsed: float) -> None: ...


class Marker(Item):
    label_sides: tuple[Side, ...] = tuple(Side)

    def __init__(self, fields: Fields, screens: Screens) -> None:
        super().__init__(fields, screens)
        self._read_shape(fields)
        self._label = self._make_label(fields.text("label"), screens)

    @property
    def bounds(self) -> QRectF:
        return self.shape_bounds.united(self._label.bounds) if self._label else self.shape_bounds

    @property
    @abstractmethod
    def shape_bounds(self) -> QRectF: ...

    @property
    @abstractmethod
    def label_target(self) -> QRectF: ...

    def paint(self, painter: QPainter, screen: QRectF, elapsed: float) -> None:
        self._paint_shape(painter, screen, elapsed)
        if self._label:
            self._label.paint(painter)

    @abstractmethod
    def _read_shape(self, fields: Fields) -> None: ...

    @abstractmethod
    def _paint_shape(self, painter: QPainter, screen: QRectF, elapsed: float) -> None: ...

    def _make_label(self, text: str, screens: Screens) -> Bubble | None:
        if not text.strip():
            return None
        target = self.label_target
        label = Bubble(text, LABEL, self.color, screens.nearest(target.center()))
        label.point_at(target, self.label_sides, LABEL_GAP)
        return label
