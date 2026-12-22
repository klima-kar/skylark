import math
from collections.abc import Callable

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QColor, QFont, QFontMetricsF, QPainter, QPen

COLOR_NAMES = {
    "red": "#ef4444",
    "orange": "#ff8a3c",
    "yellow": "#facc15",
    "green": "#22c55e",
    "blue": "#3daee9",
    "violet": "#a78bfa",
    "purple": "#a78bfa",
}
MARK_COLOR = "#ff5a3c"
ASSISTANT_COLOR = "violet"
TAG_COLOR = "yellow"

BRIGHT_TEXT = QColor(246, 246, 250)
FAINT_TEXT = QColor(180, 180, 194)
CONTRAST_UNDER_STROKE = QColor(0, 0, 0, 120)

PULSE_SECONDS = 1.2


class Face:
    def __init__(self, pixels: int, weight: QFont.Weight) -> None:
        self.font = QFont()
        self.font.setPixelSize(pixels)
        self.font.setWeight(weight)
        self.metrics = QFontMetricsF(self.font)


def pulse(elapsed: float) -> float:
    return math.sin(2 * math.pi * elapsed / PULSE_SECONDS)


def translucent(color: QColor, opacity: float) -> QColor:
    result = QColor(color)
    result.setAlphaF(opacity)
    return result


def round_pen(color: QColor, width: float) -> QPen:
    return QPen(color, width, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)


def stroke_readable_on_any_background(
    painter: QPainter, color: QColor, width: float, draw: Callable[[], None]
) -> None:
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.setPen(round_pen(CONTRAST_UNDER_STROKE, width + 3))
    draw()
    painter.setPen(round_pen(color, width))
    draw()
