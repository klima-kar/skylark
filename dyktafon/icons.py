"""The mark and the tray icons, drawn with QPainter: a microphone whose cradle is a pair of wings.

idle     the panel's text colour; a small dot shows where the model is loaded
         (green = GPU, blue = CPU, pulsing amber = loading, none = not loaded)
record   the wings beat with the voice (coral = dictation, teal / blue = for the assistant)
work     violet, wings gliding slowly, with a spinning arc (transcribing / typing)
paused   grey, wings folded, struck through
error    a red exclamation dot

``python3 -m dyktafon.icons DIR`` writes the logo files (assets/).
"""

from __future__ import annotations

import math

from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap, QTransform

SIZE = 128  # drawn once, scaled down by the panel
UNIT = 64  # the grid the shapes below are drawn on

RED = QColor("#ff5d5d")
VIOLET = QColor("#a78bfa")
GREEN = QColor("#34d399")
BLUE = QColor("#4aa8ff")
AMBER = QColor("#ffb020")
GREY = QColor("#8a8f98")
TEAL = QColor("#1fd3b0")  # recording for a new voice-assistant thread (Ctrl)
SKY = QColor("#5aa9ff")  # recording that continues the last assistant thread (Shift)

# The dawn behind the mark, top to bottom.
DAWN = ((0.0, "#17224D"), (0.45, "#46508F"), (0.76, "#D9807C"), (1.0, "#FFC78A"))

CAPSULE = (25.5, 8.0, 13.0, 29.0)  # x, y, w, h


def wing(lift: float = 0.0) -> str:
    """The right wing as an SVG path. ``lift`` -1 (folded) … 0 (the logo) … 1 (raised)."""
    tip_x, tip_y = 60.5 - 3.0 * abs(lift), 13.0 - 8.0 * lift
    mid_x, mid_y = 58.5, 33.0 - 3.0 * lift
    return (f"M32 47.5 C{46.5:g} 47.5 {mid_x:g} {mid_y + 5:.2f} {tip_x:.2f} {tip_y:.2f} "
            f"C{54.5:g} {25 - 4 * lift:.2f} {49:g} {31.5 - 2 * lift:.2f} 42.6 32.6 "
            "C41.8 38.2 37.4 42 32 42 Z")


TAIL = "M32 46 L38.6 57.4 Q36.6 58.6 32 55 Q27.4 58.6 25.4 57.4 Z"


def _path(d: str) -> QPainterPath:
    """The few SVG path commands used above (absolute M C Q L Z)."""
    out, nums, cmd = QPainterPath(), [], ""
    need = {"M": 2, "L": 2, "C": 6, "Q": 4}
    for word in d.replace("Z", " Z ").replace("M", " M ").replace("C", " C ").replace("L", " L ").replace("Q", " Q ").split():
        if word == "Z":
            out.closeSubpath()
        elif word in need:
            cmd, nums = word, []
        else:
            nums.append(float(word))
            if len(nums) == need[cmd]:
                pts = [QPointF(nums[i], nums[i + 1]) for i in range(0, len(nums), 2)]
                {"M": out.moveTo, "L": out.lineTo, "C": out.cubicTo, "Q": out.quadTo}[cmd](*pts)
                nums = []
    return out


def mark(lift: float = 0.0) -> QPainterPath:
    """The whole mark on the 64 x 64 grid."""
    out = QPainterPath()
    out.setFillRule(Qt.FillRule.WindingFill)
    x, y, w, h = CAPSULE
    out.addRoundedRect(QRectF(x, y, w, h), w / 2, w / 2)
    right = _path(wing(lift))
    left = QTransform(-1, 0, 0, 1, UNIT, 0).map(right).toReversed()
    return out.united(right).united(left).united(_path(TAIL))


def _mark(p: QPainter, color: QColor, scale: float = 1.0, lift: float = 0.0) -> None:
    p.save()
    p.translate(UNIT / 2, UNIT / 2)
    p.scale(scale, scale)
    p.translate(-UNIT / 2, -UNIT / 2 - 1)
    p.fillPath(mark(lift), color)
    p.restore()


def _badge(p: QPainter, color: QColor, alpha: float = 1.0) -> None:
    c = QColor(color)
    c.setAlphaF(alpha)
    at, r = QPointF(UNIT * 0.83, UNIT * 0.82), UNIT * 0.15
    # A ring of nothing keeps the dot apart from the wing.
    p.setCompositionMode(QPainter.CompositionMode.CompositionMode_Clear)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(Qt.GlobalColor.black)
    p.drawEllipse(at, r * 1.4, r * 1.4)
    p.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)
    p.setBrush(c)
    p.drawEllipse(at, r, r)


def _canvas() -> tuple[QPixmap, QPainter]:
    pm = QPixmap(SIZE, SIZE)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.scale(SIZE / UNIT, SIZE / UNIT)
    return pm, p


def _pulse(phase: float) -> float:
    return 0.5 + 0.5 * math.sin(phase * 2 * math.pi)


def idle(fg: QColor, where: str | None, loading: bool, phase: float = 0.0) -> QIcon:
    pm, p = _canvas()
    _mark(p, fg)
    if loading:
        _badge(p, AMBER, 0.45 + 0.55 * _pulse(phase))
    elif where == "gpu":
        _badge(p, GREEN)
    elif where == "cpu":
        _badge(p, BLUE)
    p.end()
    return QIcon(pm)


def recording(level: float, phase: float, color: QColor = RED) -> QIcon:
    """The wings beat with the voice; in silence they breathe, so it is clear that it listens."""
    pm, p = _canvas()
    loud = max(0.0, min(1.0, level * 3))
    _mark(p, color, 1.0, (0.12 + 0.88 * loud) * math.sin(phase * 2 * math.pi * (1 if loud < 0.15 else 2)))
    p.end()
    return QIcon(pm)


def working(phase: float) -> QIcon:
    pm, p = _canvas()
    _mark(p, VIOLET, 0.68, 0.35 * math.sin(phase * 2 * math.pi))
    p.setPen(QPen(VIOLET, UNIT * 0.07, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
    m = UNIT * 0.05
    p.drawArc(QRectF(m, m, UNIT - 2 * m, UNIT - 2 * m), int(-phase * 360 * 16), 100 * 16)
    p.end()
    return QIcon(pm)


def paused() -> QIcon:
    pm, p = _canvas()
    _mark(p, GREY, 1.0, -0.8)
    a, b = QPointF(UNIT * 0.14, UNIT * 0.88), QPointF(UNIT * 0.86, UNIT * 0.12)
    p.setCompositionMode(QPainter.CompositionMode.CompositionMode_Clear)
    p.setPen(QPen(Qt.GlobalColor.black, UNIT * 0.18, Qt.PenStyle.SolidLine, Qt.PenCapStyle.FlatCap))
    p.drawLine(a, b)
    p.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)
    p.setPen(QPen(RED, UNIT * 0.08, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
    p.drawLine(a, b)
    p.end()
    return QIcon(pm)


def error(fg: QColor) -> QIcon:
    pm, p = _canvas()
    _mark(p, fg)
    _badge(p, RED)
    x = UNIT * 0.83
    p.setPen(QPen(QColor("white"), UNIT * 0.05, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
    p.drawLine(QPointF(x, UNIT * 0.75), QPointF(x, UNIT * 0.82))
    p.drawPoint(QPointF(x, UNIT * 0.89))
    p.end()
    return QIcon(pm)


# ---- logo files ----------------------------------------------------------------------------------


def _mark_svg(fill: str) -> str:
    x, y, w, h = CAPSULE
    return (f'<g fill="{fill}"><rect x="{x:g}" y="{y:g}" width="{w:g}" height="{h:g}" rx="{w / 2:g}"/>'
            f'<path d="{wing()}"/><path transform="matrix(-1 0 0 1 {UNIT} 0)" d="{wing()}"/><path d="{TAIL}"/></g>')


def logo_svg() -> str:
    """The app icon: the mark in the sky just before sunrise."""
    stops = "".join(f'<stop offset="{at:g}" stop-color="{c}"/>' for at, c in DAWN)
    return ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 96 96">'
            f'<defs><linearGradient id="dawn" x1="0.1" y1="0" x2="0.4" y2="1">{stops}</linearGradient></defs>'
            '<rect x="3" y="3" width="90" height="90" rx="22" fill="url(#dawn)"/>'
            f'<g transform="translate(48 47) scale(1.08) translate(-32 -32.5)">{_mark_svg("#ffffff")}</g></svg>\n')


def symbolic_svg(fill: str = "#232629") -> str:
    return f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64">{_mark_svg(fill)}</svg>\n'


if __name__ == "__main__":
    import sys
    from pathlib import Path

    folder = Path(sys.argv[1])
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "logo.svg").write_text(logo_svg(), encoding="utf-8")
    (folder / "mark.svg").write_text(symbolic_svg(), encoding="utf-8")
