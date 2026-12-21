"""Tray icons drawn with QPainter: a microphone whose colour and decorations show the state.

idle     the panel's text colour; a small dot shows where the model is loaded
         (green = GPU, blue = CPU, pulsing amber = loading, none = not loaded)
record   red microphone with sound waves that follow the voice level
work     violet microphone with a spinning arc (transcribing / typing)
paused   grey microphone, struck through
error    microphone with a red exclamation dot
"""

from __future__ import annotations

import math

from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap

SIZE = 64

RED = QColor("#ff4757")
VIOLET = QColor("#a55eea")
GREEN = QColor("#2ed573")
BLUE = QColor("#3d9bff")
AMBER = QColor("#ffa502")
GREY = QColor("#8a8f98")
TEAL = QColor("#1dd1a1")  # recording for a new voice-assistant thread (Ctrl)
SKY = QColor("#54a0ff")  # recording that continues the last assistant thread (Shift)


def _mic(p: QPainter, color: QColor, scale: float = 1.0) -> None:
    s = SIZE
    p.save()
    p.translate(s / 2, s / 2)
    p.scale(scale, scale)
    p.translate(-s / 2, -s / 2)
    # capsule
    body = QPainterPath()
    body.addRoundedRect(QRectF(s * 0.36, s * 0.08, s * 0.28, s * 0.50), s * 0.14, s * 0.14)
    p.fillPath(body, color)
    # holder, stem, base
    pen = QPen(color, s * 0.075, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
    p.setPen(pen)
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawArc(QRectF(s * 0.25, s * 0.22, s * 0.50, s * 0.50), 200 * 16, 140 * 16)
    p.drawLine(QPointF(s * 0.5, s * 0.73), QPointF(s * 0.5, s * 0.86))
    p.drawLine(QPointF(s * 0.36, s * 0.88), QPointF(s * 0.64, s * 0.88))
    p.restore()


def _badge(p: QPainter, color: QColor, alpha: float = 1.0) -> None:
    c = QColor(color)
    c.setAlphaF(alpha)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(c)
    r = SIZE * 0.15
    p.drawEllipse(QPointF(SIZE * 0.82, SIZE * 0.80), r, r)


def _canvas() -> tuple[QPixmap, QPainter]:
    pm = QPixmap(SIZE, SIZE)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    return pm, p


def idle(fg: QColor, where: str | None, loading: bool, phase: float = 0.0) -> QIcon:
    pm, p = _canvas()
    _mic(p, fg, 0.92)
    if loading:
        _badge(p, AMBER, 0.45 + 0.55 * (0.5 + 0.5 * math.sin(phase * 2 * math.pi)))
    elif where == "gpu":
        _badge(p, GREEN)
    elif where == "cpu":
        _badge(p, BLUE)
    p.end()
    return QIcon(pm)


def recording(level: float, phase: float, color: QColor = RED) -> QIcon:
    pm, p = _canvas()
    s = SIZE
    _mic(p, color, 0.78)
    # sound waves on both sides, louder voice = more and brighter arcs
    for i in range(3):
        strength = max(0.0, min(1.0, level * 3 - i))
        if strength <= 0.02:
            continue
        c = QColor(color)
        c.setAlphaF(0.35 + 0.65 * strength)
        p.setPen(QPen(c, s * 0.055, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        r = s * (0.40 + 0.09 * i)
        rect = QRectF(s / 2 - r, s * 0.40 - r, 2 * r, 2 * r)
        p.drawArc(rect, -35 * 16, 70 * 16)
        p.drawArc(rect, 145 * 16, 70 * 16)
    if level < 0.05:  # silent: a gentle breathing dot so it is clear it listens
        _badge(p, color, 0.4 + 0.4 * (0.5 + 0.5 * math.sin(phase * 2 * math.pi)))
    p.end()
    return QIcon(pm)


def working(phase: float) -> QIcon:
    pm, p = _canvas()
    s = SIZE
    _mic(p, VIOLET, 0.72)
    pen = QPen(VIOLET, s * 0.07, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
    p.setPen(pen)
    p.drawArc(QRectF(s * 0.06, s * 0.06, s * 0.88, s * 0.88), int(-phase * 360 * 16), 100 * 16)
    p.end()
    return QIcon(pm)


def paused() -> QIcon:
    pm, p = _canvas()
    s = SIZE
    _mic(p, GREY, 0.92)
    p.setPen(QPen(QColor("#e05555"), s * 0.08, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
    p.drawLine(QPointF(s * 0.18, s * 0.86), QPointF(s * 0.82, s * 0.14))
    p.end()
    return QIcon(pm)


def error(fg: QColor) -> QIcon:
    pm, p = _canvas()
    _mic(p, fg, 0.92)
    _badge(p, RED)
    p.setPen(QPen(QColor("white"), SIZE * 0.05, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
    p.drawLine(QPointF(SIZE * 0.82, SIZE * 0.73), QPointF(SIZE * 0.82, SIZE * 0.80))
    p.drawPoint(QPointF(SIZE * 0.82, SIZE * 0.87))
    p.end()
    return QIcon(pm)
