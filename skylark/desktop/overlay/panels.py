from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import QColor, QFont, QPainter, QPen

from skylark.desktop.overlay.bubble import SPEECH, Bubble
from skylark.desktop.overlay.fields import Fields, RequestError
from skylark.desktop.overlay.geometry import Screens, Side, grown, preferring, united
from skylark.desktop.overlay.item import Item
from skylark.desktop.overlay.palette import (
    ASSISTANT_COLOR,
    BRIGHT_TEXT,
    FAINT_TEXT,
    TAG_COLOR,
    Face,
    pulse,
    translucent,
)


class Speech(Item):
    gap = 4

    def __init__(self, fields: Fields, screens: Screens) -> None:
        super().__init__(fields, screens)
        text = fields.text("text")
        if not text.strip():
            raise fields.invalid("'text' is empty")
        sides = _sides(fields)
        if fields.raw("x") is None and fields.raw("y") is None:
            self._bubble = Bubble(text, SPEECH, self.color, _named_screen(fields, screens))
            return
        point = fields.point()
        self._bubble = Bubble(text, SPEECH, self.color, screens.nearest(point))
        self._bubble.point_at(QRectF(point, point), sides, self.gap)

    @property
    def bounds(self) -> QRectF:
        return self._bubble.bounds

    def paint(self, painter: QPainter, screen: QRectF, elapsed: float) -> None:
        self._bubble.paint(painter)


def _sides(fields: Fields) -> tuple[Side, ...]:
    anchor = fields.text("anchor") or "auto"
    if anchor == "auto":
        return tuple(Side)
    if anchor not in Side:
        raise fields.invalid(f"unknown anchor {anchor!r}")
    return preferring(Side(anchor))


def _named_screen(fields: Fields, screens: Screens) -> QRectF:
    name = fields.text("screen")
    if not name:
        return screens.first
    if name not in screens.areas:
        raise fields.invalid(f"unknown screen {name!r}")
    return screens.areas[name]


class Status(Item):
    default_color = ASSISTANT_COLOR
    background = QColor(18, 18, 24, 236)
    max_text_width = 620
    max_radius = 20
    padding_y = 10
    dot_x = 22
    text_x = 40
    padding_right = 18
    distance_from_top = 14

    def __init__(self, fields: Fields, screens: Screens) -> None:
        super().__init__(fields, screens)
        self.animated = fields.flag("busy")
        elide = _elide_mode(still_speaking=fields.flag("live"))
        faces = {"text": Face(17, QFont.Weight.Medium), "sub": Face(14, QFont.Weight.Normal)}
        texts = {name: " ".join(fields.text(name).split()) for name in faces}
        self._lines = [
            (face, face.metrics.elidedText(texts[name], elide, self.max_text_width))
            for name, face in faces.items()
            if texts[name]
        ]
        if not self._lines:
            raise fields.invalid("'text' is empty")
        self._rect = self._place(screens.areas.get(fields.text("screen"), screens.first))

    @property
    def bounds(self) -> QRectF:
        return self._rect.adjusted(-10, -8, 10, 12)

    @property
    def animated_bounds(self) -> QRectF:
        return QRectF(self._rect.left() + 6, self._rect.center().y() - 14, 32, 28)

    def paint(self, painter: QPainter, screen: QRectF, elapsed: float) -> None:
        self._paint_pill(painter)
        self._paint_dot(painter, 0.5 + 0.5 * pulse(elapsed) if self.animated else 0.0)
        self._paint_lines(painter)

    def _place(self, screen: QRectF) -> QRectF:
        text_width = max(face.metrics.horizontalAdvance(text) for face, text in self._lines)
        width = self.text_x + text_width + self.padding_right
        height = sum(face.metrics.height() for face, _ in self._lines) + 2 * self.padding_y
        return QRectF(screen.center().x() - width / 2, screen.top() + self.distance_from_top, width, height)

    def _paint_pill(self, painter: QPainter) -> None:
        radius = min(self._rect.height() / 2, self.max_radius)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        for width, alpha in ((10, 14), (5, 26)):
            painter.setPen(QPen(QColor(0, 0, 0, alpha), width))
            painter.drawRoundedRect(self._rect.translated(0, 2), radius, radius)
        painter.setPen(QPen(QColor(255, 255, 255, 40), 1))
        painter.setBrush(self.background)
        painter.drawRoundedRect(self._rect, radius, radius)

    def _paint_dot(self, painter: QPainter, glow: float) -> None:
        center = QPointF(self._rect.left() + self.dot_x, self._rect.center().y())
        halo_radius = 7 + 4 * glow
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(translucent(self.color, 0.12 + 0.25 * glow))
        painter.drawEllipse(center, halo_radius, halo_radius)
        painter.setBrush(self.color)
        painter.drawEllipse(center, 5, 5)

    def _paint_lines(self, painter: QPainter) -> None:
        x, y = self._rect.left() + self.text_x, self._rect.top() + self.padding_y
        painter.setPen(BRIGHT_TEXT)
        for face, text in self._lines:
            painter.setFont(face.font)
            painter.drawText(QPointF(x, y + face.metrics.ascent()), text)
            painter.setPen(FAINT_TEXT)
            y += face.metrics.height()


def _elide_mode(still_speaking: bool) -> Qt.TextElideMode:
    return Qt.TextElideMode.ElideLeft if still_speaking else Qt.TextElideMode.ElideRight


class Tags(Item):
    default_color = TAG_COLOR
    max_count = 500
    max_length = 8

    def __init__(self, fields: Fields, screens: Screens) -> None:
        super().__init__(fields, screens)
        tags = fields.raw("tags")
        if not isinstance(tags, list) or not 1 <= len(tags) <= self.max_count:
            raise fields.invalid(f"needs a list of 1 to {self.max_count} [x, y, text]")
        self._face = Face(14, QFont.Weight.Bold)
        self._tags = [self._read_tag(tag) for tag in tags]

    @property
    def bounds(self) -> QRectF:
        return grown(united(rect for rect, _ in self._tags), 2)

    def paint(self, painter: QPainter, screen: QRectF, elapsed: float) -> None:
        painter.setFont(self._face.font)
        painter.setBrush(self.color)
        for rect, text in self._tags:
            if not rect.intersects(screen):
                continue
            painter.setPen(QPen(QColor(0, 0, 0, 200), 1))
            painter.drawRoundedRect(rect, 3, 3)
            painter.setPen(QColor(10, 10, 14))
            painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, text)

    def _read_tag(self, tag: object) -> tuple[QRectF, str]:
        if not isinstance(tag, list) or len(tag) != 3:
            raise RequestError("tags: each one is [x, y, text]")
        x, y, label = tag
        text = str(label)[: self.max_length]
        width = self._face.metrics.horizontalAdvance(text) + 8
        place = Fields({"x": x, "y": y})
        return QRectF(place.number("x"), place.number("y"), width, self._face.metrics.height() + 1), text
