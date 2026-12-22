"""On-screen drawing overlay for the voice assistant (speech bubbles, rings, arrows...).

Runs as its own process, one transparent, click-through, full-screen layer-shell
window per screen named in ``--screens`` (none named = every screen):

    QT_WAYLAND_SHELL_INTEGRATION=layer-shell /usr/bin/python3 -I overlay.py --screens DP-2,DP-1

Protocol: JSON lines on stdin, exactly one JSON reply line on stdout per request.
At start it prints ``{"event": "ready", "screens": [{"name", "x", "y", "w", "h"}]}``.

Requests (an optional "id" field is echoed back in the reply):
  {"op": "show", "items": [...], "seconds": 8, "replace": true}
        -> {"ok": true, "group": N}.  seconds=0 keeps the items until cleared.
        "tag": "hud" names the group: it replaces only the group with the same tag, at once and
        without a fade, and other shows leave it alone.
  {"op": "clear"}   fade out everything but "hud"; with "tag" only that group -> {"ok": true}
  {"op": "veil", "on": true}   hide the "hud" group for a moment (screenshots)  -> {"ok": true}
  {"op": "ping"}                                  -> {"ok": true}
  {"op": "quit"}                                  -> {"ok": true}, then exit
Errors: {"ok": false, "error": "..."}.  EOF on stdin also exits.

Items (coordinates are global logical desktop pixels; "color" is "#rrggbb"/"#rgb"
or a name: red, orange, yellow, green, blue, violet tuned for the screen, else an SVG colour
name; default #ff5a3c):
  {"type": "text", "text": "...", "x":, "y":, "anchor": "auto|above|below|left|right",
   "screen": "DP-2"}            speech bubble; without x/y at the bottom centre of
                                "screen" (default: first --screens entry)
  {"type": "circle", "x":, "y":, "r": 40, "label": ""}    pulsing ring
  {"type": "box", "x":, "y":, "w":, "h":, "label": ""}     rounded outline
  {"type": "arrow", "x1":, "y1":, "x2":, "y2":, "label": ""}  label near the tail
  {"type": "highlight", "x":, "y":, "w":, "h":, "label": ""}  dims the rest of the
                                screen; only the newest highlight is drawn
  {"type": "svg", "svg": "<path .../>", "x":, "y":, "w":, "h":, "view": [w, h]}  a free drawing
                                in that rectangle; "view" = its coordinate system when the
                                markup is not a whole <svg> with its own viewBox
  {"type": "cursor", "x":, "y":}  violet "assistant pointer" (tip at x,y)
  {"type": "status", "text": "", "sub": "", "busy": true, "screen": ""}  a pill at the top centre:
                                what the assistant heard and what it is doing
  {"type": "tags", "tags": [[x, y, "7"], ...]}  small numbers next to things

The module can also be imported: ``OverlayClient`` spawns and talks to the process.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import queue
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

from PyQt6.QtCore import QByteArray, QObject, QPointF, QRectF, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QFont, QFontMetricsF, QPainter, QPainterPath, QPen, QPixmap, QPolygonF
from PyQt6.QtWidgets import QApplication, QWidget

DEFAULT_COLOR = "#ff5a3c"
CURSOR_COLOR = "#a78bfa"
COLOR_NAMES = {
    "red": "#ef4444",
    "orange": "#ff8a3c",
    "yellow": "#facc15",
    "green": "#22c55e",
    "blue": "#3daee9",
    "violet": "#a78bfa",
    "purple": "#a78bfa",
    "white": "#ffffff",
}
STATE_DIR = Path(os.environ.get("XDG_STATE_HOME", Path.home() / ".local/state")) / "dyktafon"
LOG_PATH = STATE_DIR / "overlay.log"

FADE_IN = 0.15
FADE_OUT = 0.30
FRAME_MS = 33
PULSE_PERIOD = 1.2
SCREEN_MARGIN = 16.0
MAX_ITEMS = 64
MAX_TEXT = 4000
MAX_SVG = 60_000
COORD_LIMIT = 100_000.0


# --------------------------------------------------------------------------- client


class OverlayError(Exception):
    pass


class OverlayClient:
    """Thread-safe handle on an overlay process (spawned lazily, restarted if it died).

    ``show``/``clear`` never raise: they return the reply dict, or
    ``{"ok": False, "error": ...}`` when the process cannot be started or answer.
    ``start`` raises ``OverlayError`` if the process does not become ready.
    """

    def __init__(self, screens=(), *, timeout: float = 5.0,
                 ready_timeout: float = 15.0, log_path: Path | str | None = None):
        if isinstance(screens, str):
            screens = [s for s in screens.split(",") if s.strip()]
        self.screens = [s.strip() for s in screens]
        self.timeout = timeout
        self.ready_timeout = ready_timeout
        self.log_path = Path(log_path) if log_path else LOG_PATH
        self.ready_info: dict | None = None
        self._lock = threading.RLock()
        self._proc: subprocess.Popen | None = None
        self._lines: queue.Queue | None = None
        self._log = None

    # -- lifecycle

    @property
    def alive(self) -> bool:
        return self._proc is not None and self._proc.poll() is None

    def start(self) -> dict:
        """Start the process if it is not running; returns the "ready" event."""
        with self._lock:
            if self.alive and self.ready_info is not None:
                return self.ready_info
            self._kill()
            self.log_path.parent.mkdir(parents=True, exist_ok=True)
            self._log = open(self.log_path, "ab", buffering=0)
            env = dict(os.environ, QT_WAYLAND_SHELL_INTEGRATION="layer-shell")
            cmd = [sys.executable or "/usr/bin/python3", "-I", os.path.abspath(__file__),
                   "--screens", ",".join(self.screens)]
            self._proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                          stderr=self._log, env=env, close_fds=True)
            lines: queue.Queue = queue.Queue()
            self._lines = lines
            threading.Thread(target=self._pump, args=(self._proc.stdout, lines),
                             name="overlay-reader", daemon=True).start()
            deadline = time.monotonic() + self.ready_timeout
            while True:
                msg = self._next(deadline)
                if msg is None:
                    self._kill()
                    raise OverlayError("overlay process did not become ready "
                                       f"(see {self.log_path})")
                if msg.get("event") == "ready":
                    self.ready_info = msg
                    return msg

    def close(self) -> None:
        with self._lock:
            proc = self._proc
            if proc is not None and proc.poll() is None:
                try:
                    proc.stdin.write(b'{"op":"quit"}\n')
                    proc.stdin.flush()
                    proc.stdin.close()
                    proc.wait(timeout=2)
                except (OSError, subprocess.TimeoutExpired):
                    pass
            self._kill()

    # -- requests

    def show(self, items, seconds: float = 8, replace: bool = True, tag: str = "") -> dict:
        return self.request({"op": "show", "items": list(items), "seconds": seconds,
                             "replace": bool(replace), "tag": tag})

    def clear(self, tag: str = "") -> dict:
        return self.request({"op": "clear", "tag": tag})

    def request(self, msg: dict) -> dict:
        data = (json.dumps(msg, ensure_ascii=False) + "\n").encode()
        with self._lock:
            for attempt in (1, 2):
                try:
                    self.start()
                except OverlayError as e:
                    return {"ok": False, "error": str(e)}
                try:
                    self._proc.stdin.write(data)
                    self._proc.stdin.flush()
                except OSError:
                    self._kill()  # died under us: restart once
                    if attempt == 2:
                        return {"ok": False, "error": "overlay process is not running"}
                    continue
                deadline = time.monotonic() + self.timeout
                while True:
                    reply = self._next(deadline)
                    if reply is None:
                        self._kill()
                        return {"ok": False, "error": "overlay process did not answer"}
                    if "event" not in reply:
                        return reply
        return {"ok": False, "error": "overlay process is not running"}

    # -- internals

    @staticmethod
    def _pump(stream, lines: queue.Queue) -> None:
        try:
            for raw in stream:
                try:
                    lines.put(json.loads(raw))
                except ValueError:
                    continue
        except (OSError, ValueError):
            pass
        lines.put(None)

    def _next(self, deadline: float) -> dict | None:
        try:
            msg = self._lines.get(timeout=max(0.0, deadline - time.monotonic()))
        except queue.Empty:
            return None
        return msg if isinstance(msg, dict) else None

    def _kill(self) -> None:
        proc, self._proc = self._proc, None
        self.ready_info = None
        if proc is not None:
            if proc.poll() is None:
                proc.kill()
                try:
                    proc.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    pass
            for f in (proc.stdin, proc.stdout):
                try:
                    f.close()
                except (OSError, ValueError, AttributeError):
                    pass
        if self._log is not None:
            self._log.close()
            self._log = None


# --------------------------------------------------------------------------- server
# Everything below runs only in the overlay process.


def _server_main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="dyktafon on-screen drawing overlay")
    ap.add_argument("--screens", default="",
                    help="comma-separated QScreen names to draw on (default: all)")
    args = ap.parse_args(argv)
    names = [s.strip() for s in args.screens.split(",") if s.strip()]

    # Must be set before the Wayland platform plugin loads.
    os.environ.setdefault("QT_WAYLAND_SHELL_INTEGRATION", "layer-shell")
    signal.signal(signal.SIGINT, signal.SIG_DFL)

    app = QApplication([sys.argv[0]])
    app.setApplicationName("dyktafon-overlay")
    app.setQuitOnLastWindowClosed(False)
    ctrl = Controller(names)
    ctrl.start()
    code = app.exec()
    # The stdin reader thread may still block in read(); skip interpreter teardown
    # (which would try to take the stdin buffer lock) and exit directly.
    try:
        sys.stdout.flush()
        sys.stderr.flush()
    finally:
        os._exit(code)


def _log(msg: str) -> None:
    print(f"{time.strftime('%Y-%m-%d %H:%M:%S')} overlay: {msg}", file=sys.stderr, flush=True)


# ---- helpers


def _ease(x: float) -> float:
    x = min(1.0, max(0.0, x))
    return x * x * (3 - 2 * x)


def _under() -> "QColor":
    return QColor(0, 0, 0, 120)


def _clamp(v: float, lo: float, hi: float) -> float:
    if lo > hi:
        return (lo + hi) / 2
    return min(hi, max(lo, v))


class _Invalid(ValueError):
    pass


def _num(d: dict, key: str, default=None, *, lo=-COORD_LIMIT, hi=COORD_LIMIT) -> float:
    v = d.get(key, default)
    if v is None:
        raise _Invalid(f"{d.get('type', 'item')}: missing '{key}'")
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
        raise _Invalid(f"{d.get('type', 'item')}: '{key}' must be a number")
    if not lo <= v <= hi:
        raise _Invalid(f"{d.get('type', 'item')}: '{key}' out of range")
    return float(v)


def _str(d: dict, key: str, default: str = "") -> str:
    v = d.get(key, default)
    if v is None:
        return default
    if not isinstance(v, str):
        raise _Invalid(f"{d.get('type', 'item')}: '{key}' must be a string")
    if len(v) > MAX_TEXT:
        raise _Invalid(f"{d.get('type', 'item')}: '{key}' is too long")
    return v


def _color(d: dict, default: str = DEFAULT_COLOR) -> "QColor":
    v = d.get("color") or default
    if not isinstance(v, str):
        raise _Invalid("color must be a string")
    s = COLOR_NAMES.get(v.strip().lower(), v.strip())
    c = QColor(s)
    if not c.isValid():
        raise _Invalid(f"unknown color {v!r}")
    return c


# ---- bubbles


class _Style:
    def __init__(self, px, weight, maxw, pad_l, pad_r, pad_y, radius, bar_x, bar_w,
                 tail_w, tail_h):
        self.font = QFont()
        self.font.setPixelSize(px)
        self.font.setWeight(weight)
        self.fm = QFontMetricsF(self.font)
        self.maxw, self.pad_l, self.pad_r, self.pad_y = maxw, pad_l, pad_r, pad_y
        self.radius, self.bar_x, self.bar_w = radius, bar_x, bar_w
        self.tail_w, self.tail_h = tail_w, tail_h


_STYLES: dict[str, _Style] = {}


def _style(kind: str) -> _Style:
    if kind not in _STYLES:
        if kind == "text":
            _STYLES[kind] = _Style(21, QFont.Weight.Normal, 520, 32, 20, 16, 14, 14, 4, 20, 11)
        else:
            _STYLES[kind] = _Style(16, QFont.Weight.Medium, 380, 21, 12, 7, 9, 9, 3, 14, 8)
    return _STYLES[kind]


class Bubble:
    """A laid-out speech bubble: dark rounded panel, accent bar, text, optional tail."""

    def __init__(self, text: str, kind: str, color, screen: "QRectF",
                 target: "QRectF | None", prefs: list[str], gap: float = 6.0):
        st = self.st = _style(kind)
        self.text, self.color = text, color
        flags = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop
        maxtw = st.maxw - st.pad_l - st.pad_r
        br = st.fm.boundingRect(QRectF(0, 0, maxtw, 1e6), int(flags | Qt.TextFlag.TextWordWrap), text)
        self.flags = int(flags | Qt.TextFlag.TextWordWrap)
        if br.width() > maxtw + 0.5:  # a single overlong word (URL, path): break anywhere
            self.flags = int(flags | Qt.TextFlag.TextWrapAnywhere)
            br = st.fm.boundingRect(QRectF(0, 0, maxtw, 1e6), self.flags, text)
        tw, th = math.ceil(br.width()) + 1, math.ceil(br.height())
        w, h = tw + st.pad_l + st.pad_r, th + 2 * st.pad_y
        area = screen.adjusted(SCREEN_MARGIN, SCREEN_MARGIN, -SCREEN_MARGIN, -SCREEN_MARGIN)
        h = min(h, area.height())
        self.side = None
        if target is None:
            rect = QRectF(area.center().x() - w / 2, screen.bottom() - 120 - h, w, h)
        else:
            best = None
            for side in prefs:
                r, over = self._place(side, target, w, h, area, gap)
                if best is None or over < best[2]:
                    best = (side, r, over)
                if over <= 0:
                    break
            self.side, rect, _ = best
        rect.moveLeft(_clamp(rect.left(), area.left(), area.right() - rect.width()))
        rect.moveTop(_clamp(rect.top(), area.top(), area.bottom() - rect.height()))
        self.rect = rect
        self.text_rect = QRectF(rect.left() + st.pad_l, rect.top() + st.pad_y,
                                rect.width() - st.pad_l - st.pad_r, rect.height() - 2 * st.pad_y)
        path = QPainterPath()
        path.addRoundedRect(rect, st.radius, st.radius)
        if self.side is not None:
            path = path.united(self._tail(target))
        self.path = path
        self.bounds = path.boundingRect().adjusted(-10, -8, 10, 12)

    def _place(self, side, t: "QRectF", w, h, area: "QRectF", gap):
        th = self.st.tail_h
        c = t.center()
        if side == "above":
            r = QRectF(c.x() - w / 2, t.top() - gap - th - h, w, h)
            over = area.top() - r.top()
        elif side == "below":
            r = QRectF(c.x() - w / 2, t.bottom() + gap + th, w, h)
            over = r.bottom() - area.bottom()
        elif side == "right":
            r = QRectF(t.right() + gap + th, c.y() - h / 2, w, h)
            over = r.right() - area.right()
        else:  # left
            r = QRectF(t.left() - gap - th - w, c.y() - h / 2, w, h)
            over = area.left() - r.left()
        if side in ("above", "below"):
            r.moveLeft(_clamp(r.left(), area.left(), area.right() - w))
        else:
            r.moveTop(_clamp(r.top(), area.top(), area.bottom() - h))
        return r, max(0.0, over)

    def _tail(self, t: "QRectF") -> "QPainterPath":
        st, r, c = self.st, self.rect, t.center()
        hw, th, inset = st.tail_w / 2, st.tail_h, st.radius + st.tail_w / 2
        if self.side in ("above", "below"):
            x = _clamp(c.x(), r.left() + inset, r.right() - inset)
            y0 = r.bottom() - 1 if self.side == "above" else r.top() + 1
            tip = QPointF(x, y0 + th + 1 if self.side == "above" else y0 - th - 1)
            pts = [QPointF(x - hw, y0), tip, QPointF(x + hw, y0)]
        else:
            y = _clamp(c.y(), r.top() + inset, r.bottom() - inset)
            x0 = r.left() + 1 if self.side == "right" else r.right() - 1
            tip = QPointF(x0 - th - 1 if self.side == "right" else x0 + th + 1, y)
            pts = [QPointF(x0, y - hw), tip, QPointF(x0, y + hw)]
        p = QPainterPath()
        p.moveTo(pts[0])
        p.lineTo(pts[1])
        p.lineTo(pts[2])
        p.closeSubpath()
        return p

    def paint(self, p: "QPainter") -> None:
        st, r = self.st, self.rect
        p.save()
        p.setBrush(Qt.BrushStyle.NoBrush)
        shadow = self.path.translated(0, 3)
        for width, alpha in ((14, 10), (9, 16), (5, 24), (2, 34)):
            p.setPen(QPen(QColor(0, 0, 0, alpha), width, Qt.PenStyle.SolidLine,
                          Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
            p.drawPath(shadow)
        p.setPen(QPen(QColor(255, 255, 255, 46), 1))
        p.setBrush(QColor(18, 18, 24, 235))
        p.drawPath(self.path)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(self.color)
        p.drawRoundedRect(QRectF(r.left() + st.bar_x, r.top() + st.pad_y + 1,
                                 st.bar_w, r.height() - 2 * st.pad_y - 2),
                          st.bar_w / 2, st.bar_w / 2)
        p.setFont(st.font)
        p.setPen(QColor(246, 246, 250))
        p.drawText(self.text_rect, self.flags, self.text)
        p.restore()


# ---- items


class Item:
    animated = False

    def __init__(self, ctrl: "Controller", d: dict, color_default: str = DEFAULT_COLOR):
        self.color = _color(d, color_default)
        self.label: Bubble | None = None
        self.ctrl = ctrl

    def _make_label(self, d: dict, target: "QRectF", prefs: list[str]) -> None:
        text = _str(d, "label")
        if text.strip():
            self.label = Bubble(text, "label", self.color, self.ctrl.screen_for(target.center()),
                                target, prefs, gap=6)

    def _with_label(self, r: "QRectF") -> "QRectF":
        return r.united(self.label.bounds) if self.label else r

    def bounds(self) -> "QRectF":
        raise NotImplementedError

    def anim_bounds(self) -> "QRectF":
        return self.bounds()

    def paint(self, p: "QPainter", screen: "QRectF", t: float) -> None:
        raise NotImplementedError

    @staticmethod
    def _stroke(p, color, width, draw) -> None:
        """Draw a shape with a thin dark under-stroke so it reads on light backgrounds."""
        cap, join = Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(_under(), width + 3, Qt.PenStyle.SolidLine, cap, join))
        draw()
        p.setPen(QPen(color, width, Qt.PenStyle.SolidLine, cap, join))
        draw()


class TextItem(Item):
    def __init__(self, ctrl, d):
        super().__init__(ctrl, d)
        text = _str(d, "text")
        if not text.strip():
            raise _Invalid("text: 'text' is empty")
        anchor = _str(d, "anchor", "auto") or "auto"
        order = ["above", "below", "right", "left"]
        if anchor not in ("auto", *order):
            raise _Invalid(f"text: unknown anchor {anchor!r}")
        if d.get("x") is None and d.get("y") is None:
            name = _str(d, "screen") or ctrl.screen_names[0]
            if name not in ctrl.screens:
                raise _Invalid(f"text: unknown screen {name!r}")
            self.bubble = Bubble(text, "text", self.color, ctrl.screens[name], None, [])
        else:
            pt = QPointF(_num(d, "x"), _num(d, "y"))
            prefs = order if anchor == "auto" else [anchor] + [s for s in order if s != anchor]
            self.bubble = Bubble(text, "text", self.color, ctrl.screen_for(pt),
                                 QRectF(pt, pt), prefs, gap=4)

    def bounds(self):
        return self.bubble.bounds

    def paint(self, p, screen, t):
        self.bubble.paint(p)


class CircleItem(Item):
    animated = True

    def __init__(self, ctrl, d):
        super().__init__(ctrl, d)
        self.c = QPointF(_num(d, "x"), _num(d, "y"))
        self.r = _num(d, "r", 40, lo=4, hi=2000)
        self._make_label(d, self._rect(1.07), ["right", "left", "below", "above"])

    def _rect(self, k: float) -> "QRectF":
        rr = self.r * k + 6
        return QRectF(self.c.x() - rr, self.c.y() - rr, 2 * rr, 2 * rr)

    def anim_bounds(self):
        return self._rect(1.06).adjusted(-6, -6, 6, 6)

    def bounds(self):
        return self._with_label(self.anim_bounds())

    def paint(self, p, screen, t):
        ph = math.sin(2 * math.pi * t / PULSE_PERIOD)
        rr = self.r * (1 + 0.06 * ph)
        col = QColor(self.color)
        col.setAlphaF(0.82 + 0.18 * ph)
        fill = QColor(self.color)
        fill.setAlpha(24)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(fill)
        p.drawEllipse(self.c, rr, rr)
        self._stroke(p, col, 5.5, lambda: p.drawEllipse(self.c, rr, rr))
        if self.label:
            self.label.paint(p)


class BoxItem(Item):
    def __init__(self, ctrl, d):
        super().__init__(ctrl, d)
        x, y = _num(d, "x"), _num(d, "y")
        w, h = _num(d, "w", lo=1), _num(d, "h", lo=1)
        self.rect = QRectF(x, y, w, h).adjusted(-4, -4, 4, 4)
        self._make_label(d, self.rect, ["above", "below", "right", "left"])

    def bounds(self):
        return self._with_label(self.rect.adjusted(-6, -6, 6, 6))

    def paint(self, p, screen, t):
        self._stroke(p, self.color, 4, lambda: p.drawRoundedRect(self.rect, 10, 10))
        if self.label:
            self.label.paint(p)


class ArrowItem(Item):
    def __init__(self, ctrl, d):
        super().__init__(ctrl, d)
        self.p1 = QPointF(_num(d, "x1"), _num(d, "y1"))
        self.p2 = QPointF(_num(d, "x2"), _num(d, "y2"))
        dx, dy = self.p2.x() - self.p1.x(), self.p2.y() - self.p1.y()
        length = math.hypot(dx, dy)
        if length < 8:
            raise _Invalid("arrow: too short")
        ux, uy = dx / length, dy / length
        head = min(24.0, length * 0.6)
        hw = head * 0.58
        base = QPointF(self.p2.x() - ux * head, self.p2.y() - uy * head)
        self.head = [self.p2, QPointF(base.x() - uy * hw, base.y() + ux * hw),
                     QPointF(base.x() + uy * hw, base.y() - ux * hw)]
        self.shaft_end = QPointF(self.p2.x() - ux * head * 0.7, self.p2.y() - uy * head * 0.7)
        if abs(dx) >= abs(dy):
            first = "left" if dx > 0 else "right"
        else:
            first = "above" if dy > 0 else "below"
        rest = [s for s in ("above", "below", "left", "right") if s != first]
        self._make_label(d, QRectF(self.p1, self.p1).adjusted(-4, -4, 4, 4), [first, *rest])

    def bounds(self):
        r = QRectF(self.p1, self.p2).normalized().adjusted(-24, -24, 24, 24)
        return self._with_label(r)

    def paint(self, p, screen, t):
        cap, join = Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin
        poly = QPolygonF(self.head)
        p.setPen(QPen(_under(), 9, Qt.PenStyle.SolidLine, cap, join))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawLine(self.p1, self.shaft_end)
        p.setPen(QPen(_under(), 3, Qt.PenStyle.SolidLine, cap, join))
        p.setBrush(_under())
        p.drawPolygon(poly)
        p.setPen(QPen(self.color, 6, Qt.PenStyle.SolidLine, cap, join))
        p.drawLine(self.p1, self.shaft_end)
        p.setPen(QPen(self.color, 1, Qt.PenStyle.SolidLine, cap, join))
        p.setBrush(self.color)
        p.drawPolygon(poly)
        if self.label:
            self.label.paint(p)


class HighlightItem(Item):
    def __init__(self, ctrl, d):
        super().__init__(ctrl, d)
        x, y = _num(d, "x"), _num(d, "y")
        w, h = _num(d, "w", lo=1), _num(d, "h", lo=1)
        self.hole = QRectF(x, y, w, h).adjusted(-6, -6, 6, 6)
        self.dim = [r for r in ctrl.screens.values() if r.intersects(self.hole)]
        self._make_label(d, self.hole, ["below", "above", "right", "left"])

    def bounds(self):
        r = self._with_label(self.hole.adjusted(-6, -6, 6, 6))
        for s in self.dim:
            r = r.united(s)
        return r

    def paint(self, p, screen, t):
        if screen.intersects(self.hole):
            path = QPainterPath()
            path.setFillRule(Qt.FillRule.OddEvenFill)
            path.addRect(screen)
            path.addRoundedRect(self.hole, 12, 12)
            p.fillPath(path, QColor(0, 0, 0, 115))
        self._stroke(p, self.color, 3, lambda: p.drawRoundedRect(self.hole, 12, 12))
        if self.label:
            self.label.paint(p)


class SvgItem(Item):
    def __init__(self, ctrl, d):
        from PyQt6.QtSvg import QSvgRenderer

        super().__init__(ctrl, d)
        self.rect = QRectF(_num(d, "x"), _num(d, "y"), _num(d, "w", lo=1), _num(d, "h", lo=1))
        svg = d.get("svg")
        if not isinstance(svg, str) or not svg.strip():
            raise _Invalid("svg: 'svg' is empty")
        if len(svg) > MAX_SVG:
            raise _Invalid("svg: the drawing is too long")
        if "<!" in svg.replace("<!--", ""):  # no DOCTYPE: entities could expand without end
            raise _Invalid("svg: DOCTYPE and CDATA are not allowed")
        if "<svg" not in svg[:500].lower():
            view = d.get("view")
            w, h = view if isinstance(view, list) and len(view) == 2 else (self.rect.width(), self.rect.height())
            svg = (f'<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" '
                   f'viewBox="0 0 {float(w):g} {float(h):g}">{svg}</svg>')
        renderer = QSvgRenderer(QByteArray(svg.encode()))
        if not renderer.isValid():
            raise _Invalid("svg: not valid SVG")
        renderer.setAspectRatioMode(Qt.AspectRatioMode.KeepAspectRatio)
        # Rendered once: the overlay repaints on every animation frame.
        self.pixmap = QPixmap(math.ceil(self.rect.width()), math.ceil(self.rect.height()))
        self.pixmap.fill(Qt.GlobalColor.transparent)
        p = QPainter(self.pixmap)
        p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.TextAntialiasing)
        renderer.render(p)
        p.end()

    def bounds(self):
        return self.rect

    def paint(self, p, screen, t):
        p.drawPixmap(self.rect.topLeft(), self.pixmap)


class CursorItem(Item):
    animated = True
    # Classic pointer outline, tip at (0, 0), ~31 px tall.
    SHAPE = [(a * 1.2, b * 1.2) for a, b in
             [(0, 0), (0, 22), (5.6, 16.8), (9.6, 25.6), (13.4, 24.0), (9.6, 15.4), (16.8, 15.4)]]

    def __init__(self, ctrl, d):
        super().__init__(ctrl, d, CURSOR_COLOR)
        self.tip = QPointF(_num(d, "x"), _num(d, "y"))

    def bounds(self):
        return QRectF(self.tip.x() - 26, self.tip.y() - 26, 60, 66)

    def paint(self, p, screen, t):
        ph = math.sin(2 * math.pi * t / PULSE_PERIOD)
        halo = QColor(self.color)
        halo.setAlphaF(0.22 + 0.10 * ph)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(halo)
        p.drawEllipse(self.tip, 15 + 3 * ph, 15 + 3 * ph)
        ring = QColor(self.color)
        ring.setAlphaF(0.75)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(ring, 2))
        p.drawEllipse(self.tip, 15 + 3 * ph, 15 + 3 * ph)
        x, y = self.tip.x(), self.tip.y()
        poly = QPolygonF([QPointF(x + a, y + b) for a, b in self.SHAPE])
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(0, 0, 0, 90))
        p.drawPolygon(poly.translated(1.5, 2.5))
        p.setPen(QPen(QColor(255, 255, 255), 1.8, Qt.PenStyle.SolidLine,
                      Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        p.setBrush(self.color)
        p.drawPolygon(poly)


class StatusItem(Item):
    """A quiet pill under the top edge: a dot, one line, and a fainter line below it."""

    MAXW = 620

    def __init__(self, ctrl, d):
        super().__init__(ctrl, d, CURSOR_COLOR)
        self.animated = d.get("busy") is True
        name = _str(d, "screen")
        screens = ctrl.screens
        screen = screens.get(name) or screens[ctrl.screen_names[0]]
        self.fonts = []
        for px, weight in ((17, QFont.Weight.Medium), (14, QFont.Weight.Normal)):
            f = QFont()
            f.setPixelSize(px)
            f.setWeight(weight)
            self.fonts.append((f, QFontMetricsF(f)))
        self.lines = []
        for key, (f, fm) in zip(("text", "sub"), self.fonts):
            text = " ".join(_str(d, key).split())
            if text:
                # The end matters most while the user is still speaking, the beginning later.
                mode = Qt.TextElideMode.ElideLeft if d.get("live") is True else Qt.TextElideMode.ElideRight
                self.lines.append((f, fm, fm.elidedText(text, mode, self.MAXW)))
        if not self.lines:
            raise _Invalid("status: 'text' is empty")
        w = max(fm.horizontalAdvance(t) for _, fm, t in self.lines) + 58
        h = sum(fm.height() for _, fm, _ in self.lines) + 20
        self.rect = QRectF(screen.center().x() - w / 2, screen.top() + 14, w, h)

    def bounds(self):
        return self.rect.adjusted(-10, -8, 10, 12)

    def anim_bounds(self):
        r = self.rect
        return QRectF(r.left() + 6, r.center().y() - 14, 32, 28)

    def paint(self, p, screen, t):
        r = self.rect
        radius = min(r.height() / 2, 20)
        p.setBrush(Qt.BrushStyle.NoBrush)
        for width, alpha in ((10, 14), (5, 26)):
            p.setPen(QPen(QColor(0, 0, 0, alpha), width))
            p.drawRoundedRect(r.translated(0, 2), radius, radius)
        p.setPen(QPen(QColor(255, 255, 255, 40), 1))
        p.setBrush(QColor(18, 18, 24, 236))
        p.drawRoundedRect(r, radius, radius)
        ph = 0.5 + 0.5 * math.sin(2 * math.pi * t / PULSE_PERIOD) if self.animated else 0.0
        c = QPointF(r.left() + 22, r.center().y())
        halo = QColor(self.color)
        halo.setAlphaF(0.12 + 0.25 * ph)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(halo)
        p.drawEllipse(c, 7 + 4 * ph, 7 + 4 * ph)
        p.setBrush(self.color)
        p.drawEllipse(c, 5, 5)
        y = r.top() + 10
        for i, (f, fm, text) in enumerate(self.lines):
            p.setFont(f)
            p.setPen(QColor(246, 246, 250) if i == 0 else QColor(180, 180, 194))
            p.drawText(QPointF(r.left() + 40, y + fm.ascent()), text)
            y += fm.height()


class TagsItem(Item):
    """Numbers next to things on the screen, for "click seven"."""

    def __init__(self, ctrl, d):
        super().__init__(ctrl, d, "yellow")
        raw = d.get("tags")
        if not isinstance(raw, list) or not raw or len(raw) > 500:
            raise _Invalid("tags: needs a list of 1 to 500 [x, y, text]")
        self.font = QFont()
        self.font.setPixelSize(14)
        self.font.setWeight(QFont.Weight.Bold)
        fm = QFontMetricsF(self.font)
        self.tags = []
        for tag in raw:
            if not isinstance(tag, list) or len(tag) != 3:
                raise _Invalid("tags: each one is [x, y, text]")
            x, y = _num({"x": tag[0]}, "x"), _num({"y": tag[1]}, "y")
            text = str(tag[2])[:8]
            self.tags.append((QRectF(x, y, fm.horizontalAdvance(text) + 8, fm.height() + 1), text))

    def bounds(self):
        b = QRectF()
        for r, _ in self.tags:
            b = b.united(r)
        return b.adjusted(-2, -2, 2, 2)

    def paint(self, p, screen, t):
        p.setFont(self.font)
        for r, text in self.tags:
            if not r.intersects(screen):
                continue
            p.setPen(QPen(QColor(0, 0, 0, 200), 1))
            p.setBrush(self.color)
            p.drawRoundedRect(r, 3, 3)
            p.setPen(QColor(10, 10, 14))
            p.drawText(r, Qt.AlignmentFlag.AlignCenter, text)


ITEM_TYPES = {"text": TextItem, "circle": CircleItem, "box": BoxItem, "arrow": ArrowItem,
              "highlight": HighlightItem, "svg": SvgItem, "cursor": CursorItem,
              "status": StatusItem, "tags": TagsItem}


class Group:
    def __init__(self, gid: int, items: list[Item], tag: str = ""):
        self.id, self.items, self.tag = gid, items, tag
        self.t0 = time.monotonic()
        self.fade_t: float | None = None
        self.fade_from = 1.0
        self.timer = None
        b = None
        for it in items:
            b = it.bounds() if b is None else b.united(it.bounds())
        self.bounds = b if b is not None else QRectF()
        self.animated = any(it.animated for it in items)

    def alpha(self, now: float) -> float:
        a = _ease((now - self.t0) / FADE_IN)
        if self.fade_t is not None:
            a = min(a, self.fade_from * (1 - _ease((now - self.fade_t) / FADE_OUT)))
        return max(0.0, a)

    def fading(self, now: float) -> bool:
        return now - self.t0 < FADE_IN or self.fade_t is not None

    def done(self, now: float) -> bool:
        return self.fade_t is not None and now - self.fade_t >= FADE_OUT

    def start_fade(self, now: float) -> None:
        if self.fade_t is None:
            self.fade_from = self.alpha(now)
            self.fade_t = now
        if self.timer is not None:
            self.timer.stop()


# ---- Qt objects


class OverlayWindow(QWidget):
    def __init__(self, ctrl, screen):
        flags = (Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint
                 | Qt.WindowType.WindowTransparentForInput | Qt.WindowType.Tool
                 | Qt.WindowType.WindowDoesNotAcceptFocus)
        super().__init__(None, flags)
        self.ctrl, self.qscreen = ctrl, screen
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setWindowTitle("dyktafon overlay")
        self._logged: set[str] = set()
        self.place()
        # LayerShellQt::Window only exists once the surface was shown, and its first
        # configure uses the defaults (top layer, shrunk to the usable area). Show the
        # (still empty, fully transparent) window once now so the properties are in
        # place for every later show.
        self.show_overlay()
        self.hide()

    def place(self):
        self.setScreen(self.qscreen)
        self.setGeometry(self.qscreen.geometry())
        self.srect = QRectF(self.qscreen.geometry())

    def show_overlay(self):
        self.place()
        self.winId()
        self._layer_props("before show")
        self.show()
        self._layer_props("after show")
        self.place()

    def _layer_props(self, when: str):
        """Configure the layer surface through LayerShellQt::Window's Q_PROPERTYs:
        overlay layer (above fullscreen windows), no keyboard focus, and exclusive
        zone -1 so it covers panels instead of being shrunk to the usable area."""
        wh = self.windowHandle()
        if wh is None:
            return
        wh.setProperty("_q_showWithoutActivating", True)
        for ch in wh.children():
            if ch.metaObject().className() == "LayerShellQt::Window":
                ok = (ch.setProperty("layer", 3),                  # LayerOverlay
                      ch.setProperty("keyboardInteractivity", 0),  # KeyboardInteractivityNone
                      ch.setProperty("exclusionZone", -1))
                if when not in self._logged:
                    self._logged.add(when)
                    _log(f"{self.qscreen.name()}: layer-shell props set {when}: {ok}")

    def paintEvent(self, ev):
        p = QPainter(self)
        p.setCompositionMode(QPainter.CompositionMode.CompositionMode_Source)
        p.fillRect(ev.rect(), Qt.GlobalColor.transparent)
        p.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)
        p.setRenderHints(QPainter.RenderHint.Antialiasing
                         | QPainter.RenderHint.TextAntialiasing)
        p.translate(-self.srect.topLeft())
        self.ctrl.paint(p, self.srect)
        p.end()

class StdinReader(QObject):
    line = pyqtSignal(bytes)
    eof = pyqtSignal()

    def start(self):
        threading.Thread(target=self._run, name="stdin", daemon=True).start()

    def _run(self):
        try:
            for raw in sys.stdin.buffer:
                self.line.emit(raw)
        except (OSError, ValueError):
            pass
        self.eof.emit()

class Controller(QObject):
    def __init__(self, names):
        super().__init__()
        self.wanted = names
        self.windows: dict[str, OverlayWindow] = {}
        self.groups: list[Group] = []
        self.veiled = False  # the "hud" group is hidden: a screenshot is being taken
        self.next_gid = 1
        self.tick = QTimer(self)
        self.tick.setInterval(FRAME_MS)
        self.tick.timeout.connect(self._on_tick)
        self.reader = StdinReader()
        self.reader.line.connect(self._on_line)
        self.reader.eof.connect(self._quit)
        app = QApplication.instance()
        app.screenAdded.connect(lambda s: self._sync_screens())
        app.screenRemoved.connect(lambda s: QTimer.singleShot(0, self._sync_screens))
        self._sync_screens()

    # -- screens

    @property
    def screens(self) -> dict[str, "QRectF"]:
        return {n: w.srect for n, w in self.windows.items()}

    @property
    def screen_names(self) -> list[str]:
        return [n for n in self.wanted if n in self.windows] or list(self.windows)

    def _sync_screens(self):
        present = {s.name(): s for s in QApplication.screens()}
        names = [n for n in self.wanted if n in present] if self.wanted else list(present)
        if not names and present:
            prim = QApplication.primaryScreen()
            names = [prim.name()] if prim else [next(iter(present))]
            _log(f"none of {self.wanted} found (have {list(present)}); using {names}")
        for n in list(self.windows):
            if n not in names or self.windows[n].qscreen is not present.get(n):
                self.windows.pop(n).deleteLater()
        for n in names:
            if n not in self.windows:
                win = OverlayWindow(self, present[n])
                present[n].geometryChanged.connect(lambda _g, w=win: (w.place(), w.update()))
                self.windows[n] = win
        self._update_visibility()

    def screen_for(self, pt: "QPointF") -> "QRectF":
        rects = [self.windows[n].srect for n in self.screen_names]
        for r in rects:
            if r.contains(pt):
                return r

        def dist(r):
            return math.hypot(pt.x() - _clamp(pt.x(), r.left(), r.right()),
                              pt.y() - _clamp(pt.y(), r.top(), r.bottom()))
        return min(rects, key=dist)

    # -- protocol

    def start(self):
        self._send({"event": "ready", "screens": [
            {"name": n, "x": int(r.x()), "y": int(r.y()), "w": int(r.width()),
             "h": int(r.height())} for n, r in ((n, self.windows[n].srect)
                                                 for n in self.screen_names)]})
        self.reader.start()

    def _send(self, obj: dict):
        try:
            sys.stdout.write(json.dumps(obj, ensure_ascii=False) + "\n")
            sys.stdout.flush()
        except (OSError, ValueError):
            self._quit()

    def _on_line(self, raw: bytes):
        if not raw.strip():
            return
        req = None
        try:
            req = json.loads(raw)
            if not isinstance(req, dict):
                raise _Invalid("request must be a JSON object")
            reply = self._handle(req)
        except _Invalid as e:
            reply = {"ok": False, "error": str(e)}
        except ValueError as e:
            reply = {"ok": False, "error": f"bad JSON: {e}"}
        except Exception as e:  # never die on one bad request
            _log(f"error handling request: {e!r}")
            reply = {"ok": False, "error": f"internal error: {e}"}
        if isinstance(req, dict) and "id" in req:
            reply["id"] = req["id"]
        self._send(reply)
        if isinstance(req, dict) and req.get("op") == "quit":
            self._quit()

    def _handle(self, req: dict) -> dict:
        op = req.get("op")
        if op == "show":
            return self._show(req)
        if op == "clear":
            self.clear(_str(req, "tag"))
            return {"ok": True}
        if op == "veil":
            self.veiled = req.get("on") is True
            self._update_visibility()
            self._dirty([g.bounds for g in self.groups if g.tag == "hud"])
            return {"ok": True, "hidden": any(g.tag == "hud" for g in self.groups)}
        if op in ("quit", "ping"):
            return {"ok": True}
        raise _Invalid(f"unknown op {op!r}")

    def _show(self, req: dict) -> dict:
        if not self.windows:
            raise _Invalid("no screens to draw on")
        raw_items = req.get("items")
        if not isinstance(raw_items, list) or not raw_items:
            raise _Invalid("'items' must be a non-empty list")
        if len(raw_items) > MAX_ITEMS:
            raise _Invalid(f"too many items (max {MAX_ITEMS})")
        seconds = _num(req, "seconds", 8, lo=0, hi=86400)
        replace = req.get("replace", True)
        if not isinstance(replace, bool):
            raise _Invalid("'replace' must be true or false")
        items = []
        for i, d in enumerate(raw_items):
            if not isinstance(d, dict):
                raise _Invalid(f"item {i}: must be an object")
            cls = ITEM_TYPES.get(d.get("type"))
            if cls is None:
                raise _Invalid(f"item {i}: unknown type {d.get('type')!r}")
            try:
                items.append(cls(self, d))
            except _Invalid as e:
                raise _Invalid(f"item {i}: {e}") from None
        tag = _str(req, "tag")
        g = Group(self.next_gid, items, tag)
        if tag:
            for old in [o for o in self.groups if o.tag == tag]:
                if old.timer:
                    old.timer.stop()
                g.t0 = old.t0 if not old.fade_t else g.t0  # it goes on, without a new fade-in
                self.groups.remove(old)
                self._dirty([old.bounds])
        elif replace:
            self.clear()
        self.next_gid += 1
        if seconds > 0:
            g.timer = QTimer(self)
            g.timer.setSingleShot(True)
            g.timer.timeout.connect(lambda gid=g.id: self._expire(gid))
            g.timer.start(int(seconds * 1000))
        self.groups.append(g)
        self._update_visibility()
        self._dirty([g.bounds])
        self.tick.start()
        return {"ok": True, "group": g.id}

    def _expire(self, gid: int):
        for g in self.groups:
            if g.id == gid:
                g.start_fade(time.monotonic())
                self.tick.start()

    def clear(self, tag: str = ""):
        now = time.monotonic()
        for g in self.groups:
            if g.tag == tag if tag else g.tag != "hud":
                g.start_fade(now)
        if self.groups:
            self.tick.start()

    def _quit(self):
        for g in self.groups:
            if g.timer:
                g.timer.stop()
        QApplication.instance().quit()

    # -- animation / painting

    def _on_tick(self):
        now = time.monotonic()
        dirty = []
        for g in [g for g in self.groups if g.done(now)]:
            self.groups.remove(g)
            dirty.append(g.bounds)
        for g in self.groups:
            if g.fading(now):
                dirty.append(g.bounds)
            elif g.animated:
                dirty.extend(it.anim_bounds() for it in g.items if it.animated)
        self._dirty(dirty)
        self._update_visibility()
        if not any(g.fading(now) or g.animated for g in self.groups):
            self.tick.stop()

    def _dirty(self, rects):
        for w in self.windows.values():
            if not w.isVisible():
                continue
            for r in rects:
                if r.intersects(w.srect):
                    w.update(r.translated(-w.srect.topLeft()).toAlignedRect()
                             .adjusted(-2, -2, 2, 2))

    def _update_visibility(self):
        for w in self.windows.values():
            need = any(g.bounds.intersects(w.srect) for g in self.groups if not self._hidden(g))
            if need and not w.isVisible():
                w.show_overlay()
            elif not need and w.isVisible():
                w.hide()

    def _hidden(self, g: Group) -> bool:
        return self.veiled and g.tag == "hud"

    def _active_highlight(self):
        best = None
        for g in self.groups:
            for it in g.items:
                if isinstance(it, HighlightItem):
                    if best is None or g.fade_t is None or best[0].fade_t is not None:
                        best = (g, it)
        return best

    def paint(self, p: "QPainter", screen: "QRectF"):
        now = time.monotonic()
        hl = self._active_highlight()
        if hl is not None and hl[0].bounds.intersects(screen):
            g, it = hl
            p.save()
            p.setOpacity(g.alpha(now))
            it.paint(p, screen, now - g.t0)
            p.restore()
        for g in self.groups:
            if self._hidden(g) or not g.bounds.intersects(screen):
                continue
            p.setOpacity(g.alpha(now))
            t = now - g.t0
            for it in g.items:
                if isinstance(it, HighlightItem):
                    continue
                if it.bounds().intersects(screen):
                    p.save()
                    it.paint(p, screen, t)
                    p.restore()


if __name__ == "__main__":
    sys.exit(_server_main())
