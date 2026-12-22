import math
from dataclasses import dataclass

from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import QColor, QFont, QPainter, QPainterPath, QPen, QPolygonF

from skylark.desktop.overlay.geometry import Side, centred, clamp, grown, moved_inside
from skylark.desktop.overlay.palette import BRIGHT_TEXT, Face, round_pen

SCREEN_MARGIN = 16.0
DISTANCE_FROM_BOTTOM = 120
UNLIMITED_HEIGHT = 1e6
SHADOW_STROKES = ((14, 10), (9, 16), (5, 24), (2, 34))
PANEL = QColor(18, 18, 24, 235)
OUTLINE = QColor(255, 255, 255, 46)

TOP_LEFT = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop
WRAP_WORDS = int(TOP_LEFT | Qt.TextFlag.TextWordWrap)
WRAP_ANYWHERE = int(TOP_LEFT | Qt.TextFlag.TextWrapAnywhere)


@dataclass(frozen=True)
class Style:
    font_pixels: int
    font_weight: QFont.Weight
    max_width: int
    padding_left: int
    padding_right: int
    padding_y: int
    radius: int
    bar_x: int
    bar_width: int
    tail_width: int
    tail_height: int


SPEECH = Style(
    font_pixels=21,
    font_weight=QFont.Weight.Normal,
    max_width=520,
    padding_left=32,
    padding_right=20,
    padding_y=16,
    radius=14,
    bar_x=14,
    bar_width=4,
    tail_width=20,
    tail_height=11,
)
LABEL = Style(
    font_pixels=16,
    font_weight=QFont.Weight.Medium,
    max_width=380,
    padding_left=21,
    padding_right=12,
    padding_y=7,
    radius=9,
    bar_x=9,
    bar_width=3,
    tail_width=14,
    tail_height=8,
)


class Bubble:
    def __init__(self, text: str, style: Style, color: QColor, screen: QRectF) -> None:
        self._text, self._style, self._color = text, style, color
        self._face = Face(style.font_pixels, style.font_weight)
        self._area = grown(screen, -SCREEN_MARGIN)
        self._wrapping, self._width, self._height = self._measure()
        bottom = screen.bottom() - DISTANCE_FROM_BOTTOM
        self._place(
            QRectF(
                self._area.center().x() - self._width / 2, bottom - self._height, self._width, self._height
            )
        )

    def point_at(self, target: QRectF, sides: tuple[Side, ...], gap: float) -> None:
        places = {side: self._beside(target, side, gap) for side in sides}
        side = min(sides, key=lambda side: self._overflow(places[side], side))
        self._place(places[side])
        self._outline = self._outline.united(self._tail(target.center(), side))

    @property
    def bounds(self) -> QRectF:
        return self._outline.boundingRect().adjusted(-10, -8, 10, 12)

    def paint(self, painter: QPainter) -> None:
        painter.save()
        self._paint_shadow(painter)
        painter.setPen(QPen(OUTLINE, 1))
        painter.setBrush(PANEL)
        painter.drawPath(self._outline)
        self._paint_accent_bar(painter)
        self._paint_text(painter)
        painter.restore()

    def _measure(self) -> tuple[int, float, float]:
        style = self._style
        max_text_width = style.max_width - style.padding_left - style.padding_right
        wrapping, size = WRAP_WORDS, self._text_size(max_text_width, WRAP_WORDS)
        has_overlong_word = size.width() > max_text_width + 0.5
        if has_overlong_word:
            wrapping, size = WRAP_ANYWHERE, self._text_size(max_text_width, WRAP_ANYWHERE)
        width = math.ceil(size.width()) + 1 + style.padding_left + style.padding_right
        height = math.ceil(size.height()) + 2 * style.padding_y
        return wrapping, width, min(height, self._area.height())

    def _text_size(self, max_width: float, wrapping: int) -> QRectF:
        limits = QRectF(0, 0, max_width, UNLIMITED_HEIGHT)
        return self._face.metrics.boundingRect(limits, wrapping, self._text)

    def _place(self, rect: QRectF) -> None:
        self._rect = moved_inside(rect, self._area)
        self._outline = QPainterPath()
        self._outline.addRoundedRect(self._rect, self._style.radius, self._style.radius)

    def _beside(self, target: QRectF, side: Side, gap: float) -> QRectF:
        width, height, center = self._width, self._height, target.center()
        rect = centred(center, width, height)
        distance = gap + self._style.tail_height
        match side:
            case Side.ABOVE:
                rect.moveTop(target.top() - distance - height)
            case Side.BELOW:
                rect.moveTop(target.bottom() + distance)
            case Side.RIGHT:
                rect.moveLeft(target.right() + distance)
            case Side.LEFT:
                rect.moveLeft(target.left() - distance - width)
        return rect

    def _overflow(self, rect: QRectF, side: Side) -> float:
        area = self._area
        match side:
            case Side.ABOVE:
                overflow = area.top() - rect.top()
            case Side.BELOW:
                overflow = rect.bottom() - area.bottom()
            case Side.RIGHT:
                overflow = rect.right() - area.right()
            case Side.LEFT:
                overflow = area.left() - rect.left()
        return max(0.0, overflow)

    def _tail(self, target: QPointF, side: Side) -> QPainterPath:
        style, rect = self._style, self._rect
        half = style.tail_width / 2
        inset = style.radius + half
        outwards = 1 if side in (Side.ABOVE, Side.LEFT) else -1
        length = outwards * (style.tail_height + 1)
        if side in (Side.ABOVE, Side.BELOW):
            x = clamp(target.x(), rect.left() + inset, rect.right() - inset)
            y = (rect.bottom() if side is Side.ABOVE else rect.top()) - outwards
            corners = [QPointF(x - half, y), QPointF(x, y + length), QPointF(x + half, y)]
        else:
            x = (rect.right() if side is Side.LEFT else rect.left()) - outwards
            y = clamp(target.y(), rect.top() + inset, rect.bottom() - inset)
            corners = [QPointF(x, y - half), QPointF(x + length, y), QPointF(x, y + half)]
        tail = QPainterPath()
        tail.addPolygon(QPolygonF(corners))
        tail.closeSubpath()
        return tail

    def _paint_shadow(self, painter: QPainter) -> None:
        shadow = self._outline.translated(0, 3)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        for width, alpha in SHADOW_STROKES:
            painter.setPen(round_pen(QColor(0, 0, 0, alpha), width))
            painter.drawPath(shadow)

    def _paint_accent_bar(self, painter: QPainter) -> None:
        style, rect = self._style, self._rect
        height = rect.height() - 2 * style.padding_y - 2
        bar = QRectF(rect.left() + style.bar_x, rect.top() + style.padding_y + 1, style.bar_width, height)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(self._color)
        painter.drawRoundedRect(bar, style.bar_width / 2, style.bar_width / 2)

    def _paint_text(self, painter: QPainter) -> None:
        style = self._style
        text_area = self._rect.adjusted(
            style.padding_left, style.padding_y, -style.padding_right, -style.padding_y
        )
        painter.setFont(self._face.font)
        painter.setPen(BRIGHT_TEXT)
        painter.drawText(text_area, self._wrapping, self._text)
