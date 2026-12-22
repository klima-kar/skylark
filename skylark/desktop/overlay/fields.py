import math
from typing import Any

from PyQt6.QtCore import QPointF, QRectF
from PyQt6.QtGui import QColor

from skylark.desktop.overlay.palette import COLOR_NAMES
from skylark.desktop.overlay.protocol import Message

MAX_TEXT_LENGTH = 4000
FARTHEST_COORDINATE = 100_000.0


class RequestError(ValueError):
    pass


class Fields:
    def __init__(self, values: Message) -> None:
        self._values = values

    def raw(self, name: str) -> Any:
        return self._values.get(name)

    def invalid(self, problem: str) -> RequestError:
        return RequestError(f"{self._values.get('type', 'item')}: {problem}")

    def flag(self, name: str) -> bool:
        return self.raw(name) is True

    def number(
        self,
        name: str,
        default: float | None = None,
        low: float = -FARTHEST_COORDINATE,
        high: float = FARTHEST_COORDINATE,
    ) -> float:
        value = self._values.get(name, default)
        if value is None:
            raise self.invalid(f"missing '{name}'")
        if isinstance(value, bool) or not isinstance(value, int | float) or not math.isfinite(value):
            raise self.invalid(f"'{name}' must be a number")
        if not low <= value <= high:
            raise self.invalid(f"'{name}' out of range")
        return float(value)

    def point(self, x: str = "x", y: str = "y") -> QPointF:
        return QPointF(self.number(x), self.number(y))

    def rect(self) -> QRectF:
        x, y = self.number("x"), self.number("y")
        return QRectF(x, y, self.number("w", low=1), self.number("h", low=1))

    def text(self, name: str) -> str:
        value = self.raw(name)
        if value is None:
            return ""
        if not isinstance(value, str):
            raise self.invalid(f"'{name}' must be a string")
        if len(value) > MAX_TEXT_LENGTH:
            raise self.invalid(f"'{name}' is too long")
        return value

    def color(self, default: str) -> QColor:
        value = self.raw("color") or default
        if not isinstance(value, str):
            raise RequestError("color must be a string")
        name = value.strip()
        color = QColor(COLOR_NAMES.get(name.lower(), name))
        if not color.isValid():
            raise RequestError(f"unknown color {value!r}")
        return color
