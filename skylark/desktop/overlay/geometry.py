import math
from collections.abc import Iterable
from dataclasses import dataclass
from enum import StrEnum
from functools import reduce

from PyQt6.QtCore import QPointF, QRectF


class Side(StrEnum):
    ABOVE = "above"
    BELOW = "below"
    RIGHT = "right"
    LEFT = "left"


def preferring(side: Side, others: tuple[Side, ...] = tuple(Side)) -> tuple[Side, ...]:
    return side, *(other for other in others if other is not side)


@dataclass(frozen=True)
class Screens:
    areas: dict[str, QRectF]

    @property
    def first(self) -> QRectF:
        return next(iter(self.areas.values()))

    def nearest(self, point: QPointF) -> QRectF:
        return min(self.areas.values(), key=lambda area: _distance(point, area))


def _distance(point: QPointF, area: QRectF) -> float:
    return math.hypot(
        point.x() - clamp(point.x(), area.left(), area.right()),
        point.y() - clamp(point.y(), area.top(), area.bottom()),
    )


def clamp(value: float, low: float, high: float) -> float:
    if low > high:
        return (low + high) / 2
    return min(high, max(low, value))


def moved_inside(rect: QRectF, area: QRectF) -> QRectF:
    left = clamp(rect.left(), area.left(), area.right() - rect.width())
    top = clamp(rect.top(), area.top(), area.bottom() - rect.height())
    return QRectF(left, top, rect.width(), rect.height())


def centred(center: QPointF, width: float, height: float) -> QRectF:
    return QRectF(center.x() - width / 2, center.y() - height / 2, width, height)


def grown(rect: QRectF, margin: float) -> QRectF:
    return rect.adjusted(-margin, -margin, margin, margin)


def united(rects: Iterable[QRectF]) -> QRectF:
    return reduce(QRectF.united, rects, QRectF())
