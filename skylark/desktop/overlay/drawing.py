import math

from PyQt6.QtCore import QByteArray, QRectF, Qt
from PyQt6.QtGui import QPainter, QPixmap

from skylark.desktop.overlay.fields import Fields
from skylark.desktop.overlay.geometry import Screens
from skylark.desktop.overlay.item import Item

MAX_SVG_LENGTH = 60_000


class Drawing(Item):
    def __init__(self, fields: Fields, screens: Screens) -> None:
        super().__init__(fields, screens)
        self._rect = fields.rect()
        svg = _checked_svg(fields)
        if not _is_whole_document(svg):
            svg = _wrapped(svg, *_view_size(fields, self._rect))
        self._pixmap = _rendered_once(svg, self._rect, fields)

    @property
    def bounds(self) -> QRectF:
        return self._rect

    def paint(self, painter: QPainter, screen: QRectF, elapsed: float) -> None:
        painter.drawPixmap(self._rect.topLeft(), self._pixmap)


def _checked_svg(fields: Fields) -> str:
    svg = fields.raw("svg")
    if not isinstance(svg, str) or not svg.strip():
        raise fields.invalid("'svg' is empty")
    if len(svg) > MAX_SVG_LENGTH:
        raise fields.invalid("the drawing is too long")
    if _may_expand_entities(svg):
        raise fields.invalid("DOCTYPE and CDATA are not allowed")
    return svg


def _may_expand_entities(svg: str) -> bool:
    return "<!" in svg.replace("<!--", "")


def _is_whole_document(svg: str) -> bool:
    return "<svg" in svg[:500].lower()


def _view_size(fields: Fields, rect: QRectF) -> tuple[float, float]:
    view = fields.raw("view")
    if isinstance(view, list) and len(view) == 2:
        return float(view[0]), float(view[1])
    return rect.width(), rect.height()


def _wrapped(markup: str, width: float, height: float) -> str:
    namespaces = 'xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink"'
    return f'<svg {namespaces} viewBox="0 0 {width:g} {height:g}">{markup}</svg>'


def _rendered_once(svg: str, rect: QRectF, fields: Fields) -> QPixmap:
    from PyQt6.QtSvg import QSvgRenderer

    renderer = QSvgRenderer(QByteArray(svg.encode()))
    if not renderer.isValid():
        raise fields.invalid("not valid SVG")
    renderer.setAspectRatioMode(Qt.AspectRatioMode.KeepAspectRatio)
    pixmap = QPixmap(math.ceil(rect.width()), math.ceil(rect.height()))
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.TextAntialiasing)
    renderer.render(painter)
    painter.end()
    return pixmap
