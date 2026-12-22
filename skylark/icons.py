import math
import re
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap, QTransform

RED = QColor("#ff5d5d")
VIOLET = QColor("#a78bfa")
GREEN = QColor("#34d399")
BLUE = QColor("#4aa8ff")
AMBER = QColor("#ffb020")
GREY = QColor("#8a8f98")
TEAL = QColor("#1fd3b0")
SKY = QColor("#5aa9ff")

DAWN = ((0.0, "#17224D"), (0.45, "#46508F"), (0.76, "#D9807C"), (1.0, "#FFC78A"))

ICON_PIXELS = 128
GRID = 64
MICROPHONE = QRectF(25.5, 8.0, 13.0, 29.0)
TAIL = "M32 46 L38.6 57.4 Q36.6 58.6 32 55 Q27.4 58.6 25.4 57.4 Z"
FOLDED_WINGS = -0.8
BADGE_CENTER = QPointF(GRID * 0.83, GRID * 0.82)
BADGE_RADIUS = GRID * 0.15
QUIET = 0.15


def idle(foreground: QColor, device: str | None, loading: bool, phase: float = 0.0) -> QIcon:
    with _canvas() as (pixmap, painter):
        _paint_mark(painter, foreground)
        if loading:
            pulse = 0.5 + 0.5 * _wave(phase)
            _paint_badge(painter, AMBER, opacity=0.45 + 0.55 * pulse)
        elif device == "gpu":
            _paint_badge(painter, GREEN)
        elif device == "cpu":
            _paint_badge(painter, BLUE)
    return QIcon(pixmap)


def recording(level: float, phase: float, color: QColor = RED) -> QIcon:
    loudness = max(0.0, min(1.0, level * 3))
    beats = 1 if loudness < QUIET else 2
    with _canvas() as (pixmap, painter):
        _paint_mark(painter, color, lift=(0.12 + 0.88 * loudness) * _wave(phase * beats))
    return QIcon(pixmap)


def working(phase: float) -> QIcon:
    margin = GRID * 0.05
    circle = QRectF(margin, margin, GRID - 2 * margin, GRID - 2 * margin)
    with _canvas() as (pixmap, painter):
        _paint_mark(painter, VIOLET, lift=0.35 * _wave(phase), scale=0.68)
        painter.setPen(_round_pen(VIOLET, GRID * 0.07))
        painter.drawArc(circle, _arc_units(-phase * 360), _arc_units(100))
    return QIcon(pixmap)


def paused() -> QIcon:
    start, end = QPointF(GRID * 0.14, GRID * 0.88), QPointF(GRID * 0.86, GRID * 0.12)
    gap = QPen(Qt.GlobalColor.black, GRID * 0.18, Qt.PenStyle.SolidLine, Qt.PenCapStyle.FlatCap)
    with _canvas() as (pixmap, painter):
        _paint_mark(painter, GREY, lift=FOLDED_WINGS)
        with _erasing(painter):
            painter.setPen(gap)
            painter.drawLine(start, end)
        painter.setPen(_round_pen(RED, GRID * 0.08))
        painter.drawLine(start, end)
    return QIcon(pixmap)


def error(foreground: QColor) -> QIcon:
    x = BADGE_CENTER.x()
    with _canvas() as (pixmap, painter):
        _paint_mark(painter, foreground)
        _paint_badge(painter, RED)
        painter.setPen(_round_pen(QColor("white"), GRID * 0.05))
        painter.drawLine(QPointF(x, GRID * 0.75), QPointF(x, GRID * 0.82))
        painter.drawPoint(QPointF(x, GRID * 0.89))
    return QIcon(pixmap)


def wing(lift: float = 0.0) -> str:
    tip = f"{60.5 - 3 * abs(lift):.2f} {13 - 8 * lift:.2f}"
    leading_edge = f"C46.5 47.5 58.5 {38 - 3 * lift:.2f} {tip}"
    feathers = f"C54.5 {25 - 4 * lift:.2f} 49 {31.5 - 2 * lift:.2f} 42.6 32.6"
    return f"M32 47.5 {leading_edge} {feathers} C41.8 38.2 37.4 42 32 42 Z"


def both_wings() -> str:
    right = wing().removesuffix(" Z")
    mirrored = [f"{GRID - float(x):g} {y}" for x, y in re.findall(r"([\d.]+) ([\d.]+)", right)]
    back = mirrored[-2::-1]
    left = (f"C{' '.join(back[start : start + 3])}" for start in range(0, len(back), 3))
    return " ".join([right, *left, "Z"])


def mark(lift: float = 0.0) -> QPainterPath:
    microphone = QPainterPath()
    microphone.setFillRule(Qt.FillRule.WindingFill)
    microphone.addRoundedRect(MICROPHONE, MICROPHONE.width() / 2, MICROPHONE.width() / 2)
    right_wing = _path(wing(lift))
    left_wing = QTransform(-1, 0, 0, 1, GRID, 0).map(right_wing).toReversed()
    return microphone.united(right_wing).united(left_wing).united(_path(TAIL))


def logo_svg() -> str:
    stops = "".join(f'<stop offset="{at:g}" stop-color="{color}"/>' for at, color in DAWN)
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 96 96">'
        f'<defs><linearGradient id="dawn" x1="0.1" y1="0" x2="0.4" y2="1">{stops}</linearGradient></defs>'
        '<rect x="3" y="3" width="90" height="90" rx="22" fill="url(#dawn)"/>'
        f'<g transform="translate(48 47) scale(1.08) translate(-32 -32.5)">{_mark_svg("#ffffff")}</g></svg>\n'
    )


def symbolic_svg(fill: str = "#232629") -> str:
    return f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64">{_mark_svg(fill)}</svg>\n'


def write_logo_files(folder: Path) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "logo.svg").write_text(logo_svg(), encoding="utf-8")
    (folder / "mark.svg").write_text(symbolic_svg(), encoding="utf-8")


@contextmanager
def _canvas() -> Iterator[tuple[QPixmap, QPainter]]:
    pixmap = QPixmap(ICON_PIXELS, ICON_PIXELS)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.scale(ICON_PIXELS / GRID, ICON_PIXELS / GRID)
    try:
        yield pixmap, painter
    finally:
        painter.end()


@contextmanager
def _erasing(painter: QPainter) -> Iterator[None]:
    painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_Clear)
    yield
    painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)


def _paint_mark(painter: QPainter, color: QColor, lift: float = 0.0, scale: float = 1.0) -> None:
    painter.save()
    painter.translate(GRID / 2, GRID / 2)
    painter.scale(scale, scale)
    painter.translate(-GRID / 2, -GRID / 2 - 1)
    painter.fillPath(mark(lift), color)
    painter.restore()


def _paint_badge(painter: QPainter, color: QColor, opacity: float = 1.0) -> None:
    fill = QColor(color)
    fill.setAlphaF(opacity)
    gap_radius = BADGE_RADIUS * 1.4
    painter.setPen(Qt.PenStyle.NoPen)
    with _erasing(painter):
        painter.setBrush(Qt.GlobalColor.black)
        painter.drawEllipse(BADGE_CENTER, gap_radius, gap_radius)
    painter.setBrush(fill)
    painter.drawEllipse(BADGE_CENTER, BADGE_RADIUS, BADGE_RADIUS)


def _round_pen(color: QColor, width: float) -> QPen:
    return QPen(color, width, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)


def _wave(phase: float) -> float:
    return math.sin(phase * 2 * math.pi)


def _arc_units(degrees: float) -> int:
    return int(degrees * 16)


def _path(svg_path: str) -> QPainterPath:
    path = QPainterPath()
    commands = {
        "M": path.moveTo,
        "L": path.lineTo,
        "C": path.cubicTo,
        "Q": path.quadTo,
        "Z": path.closeSubpath,
    }
    for letter, coordinates in re.findall(r"([MLCQZ])([^MLCQZ]*)", svg_path):
        numbers = map(float, coordinates.split())
        commands[letter](*(QPointF(x, y) for x, y in zip(numbers, numbers, strict=True)))
    return path


def _mark_svg(fill: str) -> str:
    x, y, width, height = MICROPHONE.getRect()
    size = f'x="{x:g}" y="{y:g}" width="{width:g}" height="{height:g}" rx="{width / 2:g}"'
    return f'<g fill="{fill}"><rect {size}/><path d="{both_wings()}"/><path d="{TAIL}"/></g>'


if __name__ == "__main__":
    write_logo_files(Path(sys.argv[1]))
