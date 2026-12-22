import math

from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import QColor, QPainter, QPainterPath, QPen, QPolygonF

from skylark.desktop.overlay.fields import Fields
from skylark.desktop.overlay.geometry import Screens, Side, grown, preferring, united
from skylark.desktop.overlay.item import Item, Marker
from skylark.desktop.overlay.palette import (
    ASSISTANT_COLOR,
    CONTRAST_UNDER_STROKE,
    pulse,
    round_pen,
    stroke_readable_on_any_background,
    translucent,
)

STROKE_MARGIN = 6


class Circle(Marker):
    animated = True
    label_sides = (Side.RIGHT, Side.LEFT, Side.BELOW, Side.ABOVE)
    pulse_growth = 0.06
    fill_opacity = 24 / 255

    def _read_shape(self, fields: Fields) -> None:
        self._center = fields.point()
        self._radius = fields.number("r", 40, low=4, high=2000)

    @property
    def shape_bounds(self) -> QRectF:
        return grown(self._square(1 + self.pulse_growth), STROKE_MARGIN)

    @property
    def animated_bounds(self) -> QRectF:
        return self.shape_bounds

    @property
    def label_target(self) -> QRectF:
        return self._square(1.07)

    def _square(self, scale: float) -> QRectF:
        half = self._radius * scale + STROKE_MARGIN
        return QRectF(self._center.x() - half, self._center.y() - half, 2 * half, 2 * half)

    def _paint_shape(self, painter: QPainter, screen: QRectF, elapsed: float) -> None:
        beat = pulse(elapsed)
        radius = self._radius * (1 + self.pulse_growth * beat)

        def draw() -> None:
            painter.drawEllipse(self._center, radius, radius)

        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(translucent(self.color, self.fill_opacity))
        draw()
        ring = translucent(self.color, 0.82 + 0.18 * beat)
        stroke_readable_on_any_background(painter, ring, 5.5, draw)


class Box(Marker):
    def _read_shape(self, fields: Fields) -> None:
        self._rect = grown(fields.rect(), 4)

    @property
    def shape_bounds(self) -> QRectF:
        return grown(self._rect, STROKE_MARGIN)

    @property
    def label_target(self) -> QRectF:
        return self._rect

    def _paint_shape(self, painter: QPainter, screen: QRectF, elapsed: float) -> None:
        stroke_readable_on_any_background(
            painter, self.color, 4, lambda: painter.drawRoundedRect(self._rect, 10, 10)
        )


class Arrow(Marker):
    min_length = 8
    sides_along_length = (Side.ABOVE, Side.BELOW, Side.LEFT, Side.RIGHT)

    def _read_shape(self, fields: Fields) -> None:
        self._start, self._tip = fields.point("x1", "y1"), fields.point("x2", "y2")
        way = self._tip - self._start
        length = math.hypot(way.x(), way.y())
        if length < self.min_length:
            raise fields.invalid("too short")
        self.label_sides = preferring(_side_behind(way), self.sides_along_length)
        direction = way / length
        head_length = min(24.0, length * 0.6)
        across = QPointF(-direction.y(), direction.x()) * (head_length * 0.58)
        base = self._tip - direction * head_length
        self._head = QPolygonF([self._tip, base + across, base - across])
        self._shaft_end = self._tip - direction * (head_length * 0.7)

    @property
    def shape_bounds(self) -> QRectF:
        return grown(QRectF(self._start, self._tip).normalized(), 24)

    @property
    def label_target(self) -> QRectF:
        return grown(QRectF(self._start, self._start), 4)

    def _paint_shape(self, painter: QPainter, screen: QRectF, elapsed: float) -> None:
        self._paint_arrow(painter, CONTRAST_UNDER_STROKE, shaft_width=9, head_outline=3)
        self._paint_arrow(painter, self.color, shaft_width=6, head_outline=1)

    def _paint_arrow(self, painter: QPainter, color: QColor, shaft_width: int, head_outline: int) -> None:
        painter.setPen(round_pen(color, shaft_width))
        painter.drawLine(self._start, self._shaft_end)
        painter.setPen(round_pen(color, head_outline))
        painter.setBrush(color)
        painter.drawPolygon(self._head)


def _side_behind(way: QPointF) -> Side:
    if abs(way.x()) >= abs(way.y()):
        return Side.LEFT if way.x() > 0 else Side.RIGHT
    return Side.ABOVE if way.y() > 0 else Side.BELOW


class Highlight(Marker):
    label_sides = (Side.BELOW, Side.ABOVE, Side.RIGHT, Side.LEFT)
    corner_radius = 12
    dimming = QColor(0, 0, 0, 115)

    def __init__(self, fields: Fields, screens: Screens) -> None:
        super().__init__(fields, screens)
        self._dimmed_screens = [area for area in screens.areas.values() if area.intersects(self._hole)]

    def _read_shape(self, fields: Fields) -> None:
        self._hole = grown(fields.rect(), 6)

    @property
    def bounds(self) -> QRectF:
        return united([super().bounds, *self._dimmed_screens])

    @property
    def shape_bounds(self) -> QRectF:
        return grown(self._hole, STROKE_MARGIN)

    @property
    def label_target(self) -> QRectF:
        return self._hole

    def _paint_shape(self, painter: QPainter, screen: QRectF, elapsed: float) -> None:
        radius = self.corner_radius
        if screen.intersects(self._hole):
            around = QPainterPath()
            around.setFillRule(Qt.FillRule.OddEvenFill)
            around.addRect(screen)
            around.addRoundedRect(self._hole, radius, radius)
            painter.fillPath(around, self.dimming)
        stroke_readable_on_any_background(
            painter, self.color, 3, lambda: painter.drawRoundedRect(self._hole, radius, radius)
        )


class Cursor(Item):
    animated = True
    default_color = ASSISTANT_COLOR
    outline_from_tip = ((0, 0), (0, 22), (5.6, 16.8), (9.6, 25.6), (13.4, 24.0), (9.6, 15.4), (16.8, 15.4))
    scale = 1.2

    def __init__(self, fields: Fields, screens: Screens) -> None:
        super().__init__(fields, screens)
        self._tip = fields.point()
        self._outline = QPolygonF([self._tip + QPointF(x, y) * self.scale for x, y in self.outline_from_tip])

    @property
    def bounds(self) -> QRectF:
        return QRectF(self._tip.x() - 26, self._tip.y() - 26, 60, 66)

    def paint(self, painter: QPainter, screen: QRectF, elapsed: float) -> None:
        self._paint_halo(painter, pulse(elapsed))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(0, 0, 0, 90))
        painter.drawPolygon(self._outline.translated(1.5, 2.5))
        painter.setPen(round_pen(QColor("white"), 1.8))
        painter.setBrush(self.color)
        painter.drawPolygon(self._outline)

    def _paint_halo(self, painter: QPainter, beat: float) -> None:
        radius = 15 + 3 * beat
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(translucent(self.color, 0.22 + 0.10 * beat))
        painter.drawEllipse(self._tip, radius, radius)
        painter.setPen(QPen(translucent(self.color, 0.75), 2))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawEllipse(self._tip, radius, radius)
