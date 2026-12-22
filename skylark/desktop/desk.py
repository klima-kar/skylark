"""The assistant's eyes and hands on the desktop (KDE Plasma, Wayland).

- eyes: screenshots of a monitor (KWin's ScreenShot2, else Spectacle), the cursor position;
- pen: the drawing overlay (overlay.py, a separate layer-shell process);
- hands: an absolute pointer and a keyboard on /dev/uinput, windows and applications
  (windows.py), pages in the user's browser (browser.py);
- confirmation: a question shown, spoken and answered with a notification button or by voice.

Coordinates in the API are pixels of the latest screenshot of a monitor ("left"/"right", ...),
as the agent sees them. Only the monitors in ``desk_screens`` exist here (empty = all).
"""

from __future__ import annotations

import logging
import os
import subprocess
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

from evdev import AbsInfo, UInput, ecodes as e
from PyQt6.QtDBus import QDBusConnection, QDBusMessage, QDBusUnixFileDescriptor
from PyQt6.QtGui import QGuiApplication

from skylark.desktop import browser
from skylark.input import layout
from skylark.brand import ICON, NAME
from skylark.config import Config
from skylark.paths import RUNTIME_DIR
from skylark.i18n import tr
from skylark.desktop.kwin import KWin, KWinError
from skylark.matching import words
from skylark.desktop.windows import ACTIONS as WINDOW_ACTIONS, Windows, find_apps

log = logging.getLogger("skylark.desk")

SHOT_WIDTH = 1568  # WHY: the long edge models see without downscaling; text stays readable
# QImage::Format -> (Pillow mode, raw decoder mode)
_KWIN_FORMATS = {
    4: ("RGB", "BGRX"),   # Format_RGB32
    5: ("RGBA", "BGRA"),  # Format_ARGB32
    6: ("RGBA", "BGRA"),  # Format_ARGB32_Premultiplied
    13: ("RGB", "RGB"),   # Format_RGB888
    16: ("RGB", "RGBX"),  # Format_RGBX8888
    17: ("RGBA", "RGBA"), # Format_RGBA8888
    18: ("RGBA", "RGBA"), # Format_RGBA8888_Premultiplied
}

@dataclass
class Monitor:
    alias: str  # "left", "right"; see _aliases
    name: str  # "DP-2"
    x: int
    y: int
    w: int
    h: int

    @property
    def scale(self) -> float:  # screenshot pixels per logical pixel
        return SHOT_WIDTH / self.w if self.w > SHOT_WIDTH else 1.0

    def contains(self, gx: float, gy: float) -> bool:
        return self.x <= gx < self.x + self.w and self.y <= gy < self.y + self.h


class DeskError(Exception):
    pass


KEY_NAMES = {
    "ctrl": e.KEY_LEFTCTRL, "control": e.KEY_LEFTCTRL, "alt": e.KEY_LEFTALT, "altgr": e.KEY_RIGHTALT,
    "shift": e.KEY_LEFTSHIFT, "super": e.KEY_LEFTMETA, "meta": e.KEY_LEFTMETA, "win": e.KEY_LEFTMETA,
    "enter": e.KEY_ENTER, "return": e.KEY_ENTER, "esc": e.KEY_ESC, "escape": e.KEY_ESC, "tab": e.KEY_TAB,
    "backspace": e.KEY_BACKSPACE, "delete": e.KEY_DELETE, "del": e.KEY_DELETE, "insert": e.KEY_INSERT,
    "space": e.KEY_SPACE, "up": e.KEY_UP, "down": e.KEY_DOWN, "left": e.KEY_LEFT, "right": e.KEY_RIGHT,
    "home": e.KEY_HOME, "end": e.KEY_END, "pageup": e.KEY_PAGEUP, "pagedown": e.KEY_PAGEDOWN,
    "minus": e.KEY_MINUS, "-": e.KEY_MINUS, "plus": e.KEY_EQUAL, "=": e.KEY_EQUAL, "equal": e.KEY_EQUAL,
    ".": e.KEY_DOT, ",": e.KEY_COMMA, "/": e.KEY_SLASH, ";": e.KEY_SEMICOLON, "'": e.KEY_APOSTROPHE,
    "[": e.KEY_LEFTBRACE, "]": e.KEY_RIGHTBRACE, "\\": e.KEY_BACKSLASH, "`": e.KEY_GRAVE,
    "printscreen": e.KEY_SYSRQ, "menu": e.KEY_COMPOSE,
}
YES = {"tak", "jasne", "ok", "okej", "okay", "dobra", "dobrze", "zgoda", "potwierdzam", "yes", "yeah", "yep", "yup",
       "sure", "fine", "absolutely", "confirm", "allow"}
DO_IT = {"rób", "zrób", "wyślij", "dawaj", "go", "do", "send"}  # a yes only on their own or with "to", "it"...
NO = {"nie", "stop", "anuluj", "czekaj", "poczekaj", "wstrzymaj", "zostaw", "don", "cancel", "wait", "nope", "never", "abort", "hold"}
BUT = {"ale", "tylko", "najpierw", "zaraz", "później", "potem", "jeszcze", "but", "first", "only", "later", "unless", "except", "after"}
FILLERS = {"no", "a", "to", "eee", "hmm", "well", "oh"}


def yes_or_no(text: str, language: str = "en") -> str | None:
    """What a spoken answer means. "No" is a plain no except in Polish, where it is a filler
    ("no tak"). A yes with a condition ("tak, ale najpierw…") counts as no: safer to ask again."""
    said = "".join(ch if ch.isalnum() else " " for ch in text.lower()).split()
    if language != "pl" and "no" in said:
        return "no"
    while said and said[0] in FILLERS:
        said.pop(0)
    if not said:
        return None
    if said[0] in NO:
        return "no"
    if said[0] in YES:
        return "no" if (NO | BUT) & set(said) else "yes"
    if said[0] in DO_IT and set(said[1:]) <= {"to", "tak", "teraz", "już", "it", "ahead", "now"}:
        return "yes"
    return None


def _aliases(mons: list["Monitor"]) -> dict[str, "Monitor"]:
    """Spoken names by position: left/right, left/middle/right, top/bottom, else screen1, screen2..."""
    across = sorted(mons, key=lambda m: (m.x, m.y))
    down = sorted(mons, key=lambda m: (m.y, m.x))
    names = {1: ["main"], 2: ["left", "right"], 3: ["left", "middle", "right"]}.get(len(mons))
    if len(mons) == 2 and down[0].y + down[0].h <= down[1].y:
        names, across = ["top", "bottom"], down
    names = names or [f"screen{i + 1}" for i in range(len(mons))]
    for name, m in zip(names, across):
        m.alias = name
    return dict(zip(names, across))


def key_code(name: str, keys: layout.Keys | None = None) -> int:
    """``keys``: the layout in use. A shortcut is made of what its keys write there: Ctrl+Z on a German
    keyboard is the key with Z, not the one next to X."""
    n = name.strip().lower()
    key, shift, altgr = (keys or {}).get(n) or (0, True, True)
    if not shift and not altgr:
        return key
    if n in KEY_NAMES:
        return KEY_NAMES[n]
    if len(n) == 1 and (n.isalnum()):
        return getattr(e, f"KEY_{n.upper()}")
    if n.startswith("f") and n[1:].isdigit() and 1 <= int(n[1:]) <= 24:
        return getattr(e, f"KEY_F{int(n[1:])}")
    code = getattr(e, f"KEY_{n.upper()}", None)
    if isinstance(code, int):
        return code
    raise DeskError(tr("unknown key: {name}", name=name))


class Desk:
    def __init__(self, cfg: Config, say=None, overlay_factory=None) -> None:
        """``say(text, wait)`` speaks; ``overlay_factory()`` returns an overlay client. Main thread."""
        self.cfg = cfg
        self.say = say or (lambda text, wait=False: None)
        self._overlay_factory = overlay_factory
        self._overlay = None
        self._olock = threading.Lock()
        self.monitors: dict[str, Monitor] = {}
        self.desktop = (0, 0, 1, 1)
        self._read_screens()
        app = QGuiApplication.instance()
        if app is not None:
            for sig in (app.screenAdded, app.screenRemoved, app.primaryScreenChanged):
                sig.connect(lambda *_: self._read_screens())
        self.kwin = KWin()
        self.windows = Windows(self.kwin)
        self.pages = browser.Pages()
        if cfg.browser_history:
            threading.Thread(target=self._warm_pages, daemon=True, name="pages").start()
        self._shot_lock = threading.Lock()
        self._ptr: UInput | None = None
        self._kbd: UInput | None = None
        self._plock = threading.Lock()
        self._shot_n = 0
        self._confirm: dict | None = None
        threading.Thread(target=self._create_devices, daemon=True, name="desk-uinput").start()
        if self._overlay_factory:
            # WHY: pre-warm the layer-shell overlay process at startup so the first draw/click is instant.
            threading.Thread(target=self._warm_overlay, daemon=True, name="desk-overlay").start()

    def _warm_overlay(self) -> None:
        try:
            self.overlay()
        except Exception as ex:  # noqa: BLE001
            log.warning("overlay pre-warm failed: %s", ex)

    def _warm_pages(self) -> None:
        try:
            self.pages.all()
        except Exception as ex:  # noqa: BLE001
            log.warning("bookmarks and history: %s", ex)

    # ---- screens and coordinates ----------------------------------------------------------

    def _read_screens(self) -> None:
        mons, boxes = [], []
        app = QGuiApplication.instance()
        for s in (app.screens() if app else []):
            g = s.geometry()
            boxes.append((g.x(), g.y(), g.x() + g.width(), g.y() + g.height()))
            mons.append(Monitor("", s.name(), g.x(), g.y(), g.width(), g.height()))
        wanted = [m for m in mons if m.name in self.cfg.desk_screens]
        if self.cfg.desk_screens and not wanted and mons:
            log.warning("none of desk_screens %s is connected: using all", self.cfg.desk_screens)
        self.monitors = _aliases(wanted or mons)
        if boxes:
            self.desktop = (min(b[0] for b in boxes), min(b[1] for b in boxes),
                            max(b[2] for b in boxes), max(b[3] for b in boxes))
        log.info("desk monitors: %s", ", ".join(f"{a}={m.name} {m.w}x{m.h}+{m.x}+{m.y}" for a, m in self.monitors.items()))

    def monitor(self, alias: str | None) -> Monitor:
        alias = (alias or "").strip()
        for m in self.monitors.values():
            if alias in (m.alias, m.name):
                return m
        if not alias:
            return self.current_monitor()
        raise DeskError(f"unknown monitor {alias!r}: there are {', '.join(self.monitors)}")

    def current_monitor(self) -> Monitor:
        """The monitor with the mouse, else the first one."""
        pos = self.cursor_global()
        hit = self.to_image(*pos) if pos else None
        if hit:
            return hit[0]
        if not self.monitors:
            raise DeskError(tr("no monitors"))
        return next(iter(self.monitors.values()))

    def monitor_list(self) -> dict:
        return {"ok": True, "monitors": [
            {"alias": a, "name": m.name, "width": round(m.w * m.scale), "height": round(m.h * m.scale)}
            for a, m in self.monitors.items()]}

    def to_global(self, m: Monitor, x: float, y: float) -> tuple[float, float]:
        x = min(max(float(x), 0), m.w * m.scale - 1)
        y = min(max(float(y), 0), m.h * m.scale - 1)
        return m.x + x / m.scale, m.y + y / m.scale

    def to_image(self, gx: float, gy: float) -> tuple[Monitor, int, int] | None:
        for m in self.monitors.values():
            if m.contains(gx, gy):
                return m, round((gx - m.x) * m.scale), round((gy - m.y) * m.scale)
        return None

    @staticmethod
    def locked() -> bool:
        msg = QDBusMessage.createMethodCall("org.freedesktop.ScreenSaver", "/ScreenSaver",
                                            "org.freedesktop.ScreenSaver", "GetActive")
        reply = QDBusConnection.sessionBus().call(msg, timeout=500).arguments()
        return bool(reply and reply[0] is True)

    # ---- eyes -----------------------------------------------------------------------------

    def cursor_global(self) -> tuple[int, int] | None:
        """The pointer in global logical coordinates."""
        return self.kwin.cursor()

    def cursor(self) -> dict:
        pos = self.cursor_global()
        if pos is None:
            return {"ok": True, "monitor": None, "x": None, "y": None, "note": "the pointer's position is unknown"}
        hit = self.to_image(*pos)
        if hit is None:
            return {"ok": True, "monitor": None, "x": None, "y": None, "note": "the pointer is on a screen the user keeps private (desk_screens)"}
        m, x, y = hit
        return {"ok": True, "monitor": m.alias, "x": x, "y": y}

    def _capture_kwin(self, screen_name: str):
        """Capture one monitor directly from KWin's ScreenShot2 D-Bus interface (~15 ms)."""
        from PIL import Image

        rfd, wfd = os.pipe()
        buf = bytearray()

        def reader() -> None:
            with os.fdopen(rfd, "rb", buffering=0) as f:
                while True:
                    chunk = f.read(1 << 20)
                    if not chunk:
                        break
                    buf.extend(chunk)

        t = threading.Thread(target=reader, daemon=True)
        t.start()
        try:
            with self._shot_lock:
                bus = QDBusConnection.sessionBus()
                msg = QDBusMessage.createMethodCall(
                    "org.kde.KWin", "/org/kde/KWin/ScreenShot2", "org.kde.KWin.ScreenShot2", "CaptureScreen"
                )
                fd_arg = QDBusUnixFileDescriptor(wfd)
                msg.setArguments([screen_name, {"include-cursor": True, "native-resolution": False}, fd_arg])
                os.close(wfd)
                wfd = -1
                reply = bus.call(msg)
                # WHY: release our dup of wfd immediately so reader() sees EOF as soon as KWin closes its end.
                del msg, fd_arg
        finally:
            if wfd >= 0:
                os.close(wfd)
        t.join(timeout=3.0)
        if reply.type() != QDBusMessage.MessageType.ReplyMessage or not reply.arguments():
            raise DeskError(f"kwin ScreenShot2: {reply.errorMessage() or 'no reply'}")
        meta = reply.arguments()[0]
        w, h, stride, fmt = int(meta["width"]), int(meta["height"]), int(meta["stride"]), int(meta["format"])
        spec = _KWIN_FORMATS.get(fmt)
        if spec is None or len(buf) < stride * h:
            raise DeskError(f"kwin ScreenShot2: unsupported format {fmt} or short read ({len(buf)} < {stride * h})")
        mode, raw_mode = spec
        im = Image.frombuffer(mode, (w, h), bytes(buf), "raw", raw_mode, stride, 1)
        return im if im.mode == "RGB" else im.convert("RGB")

    def _capture_spectacle(self, targets: list[Monitor], single: bool) -> dict:
        """Fallback capture via Spectacle (using uncompressed BMP to skip slow PNG deflate)."""
        from PIL import Image

        with tempfile.TemporaryDirectory(dir=RUNTIME_DIR) as tmp:
            raw = Path(tmp) / "shot.bmp"
            r = subprocess.run(["spectacle", "-b", "-n", "-m" if single else "-f", "-o", str(raw)],
                               capture_output=True, text=True, timeout=20)
            if r.returncode != 0 or not raw.exists():
                raise DeskError(f"spectacle: {(r.stderr or r.stdout).strip()[:200] or r.returncode}")
            im = Image.open(raw)
            im.load()
        out = {}
        dx0, dy0, dx1, _ = self.desktop
        for m in targets:
            if single:
                crop = im
            else:
                k = im.width / (dx1 - dx0)
                crop = im.crop((round((m.x - dx0) * k), round((m.y - dy0) * k),
                                round((m.x - dx0 + m.w) * k), round((m.y - dy0 + m.h) * k)))
            out[m.alias] = crop.convert("RGB")
        return out

    def screenshot(self, which: str = "cursor") -> dict:
        """Screenshots as JPEGs sized for the model; coordinates of the other tools refer to them."""
        from PIL import Image

        t0 = time.monotonic()
        pos = self.cursor_global()
        hit = self.to_image(*pos) if pos else None
        if which in ("cursor", "", None):
            targets = [hit[0] if hit else self.current_monitor()]
        elif which in ("both", "all"):
            targets = list(self.monitors.values())
        else:
            targets = [self.monitor(which)]
        self._shot_n += 1
        shot_n = self._shot_n
        veiled = self._veil(True)
        try:
            images = {m.alias: self._capture_kwin(m.name) for m in targets}
            via = "kwin"
        except Exception as ex:  # noqa: BLE001
            log.warning("kwin screenshot fallback to spectacle: %s", ex)
            single = len(targets) == 1 and hit is not None and targets[0] is hit[0]
            images = self._capture_spectacle(targets, single)
            via = "spectacle"
        finally:
            if veiled:
                self._veil(False)

        def encode(m: Monitor) -> dict:
            w, h = round(m.w * m.scale), round(m.h * m.scale)
            out = RUNTIME_DIR / f"screen-{shot_n}-{m.alias}.jpg"
            images[m.alias].resize((w, h), Image.BILINEAR).save(out, quality=80)
            return {"monitor": m.alias, "name": m.name, "path": str(out), "width": w, "height": h}

        if len(targets) > 1:
            with ThreadPoolExecutor(max_workers=len(targets)) as pool:
                shots = list(pool.map(encode, targets))
        else:
            shots = [encode(targets[0])]
        self._prune()
        cur = None
        if hit:
            cur = {"monitor": hit[0].alias, "x": hit[1], "y": hit[2]}
        log.info("screenshot %s (%s) in %.3f s", "+".join(s["monitor"] for s in shots), via, time.monotonic() - t0)
        return {"ok": True, "shots": shots, "cursor": cur,
                "note": "Coordinates for the other tools: pixels of this image + the monitor's name."}

    def _veil(self, on: bool) -> bool:
        """Hide the status pill while the screen is captured: it must not cover what the model reads."""
        ov = self._overlay
        hidden = bool(ov and ov.alive and ov.request({"op": "veil", "on": on}).get("hidden"))
        if hidden and on:
            time.sleep(0.05)  # until the compositor has drawn without it
        return hidden

    def _prune(self, keep: int = 12) -> None:
        files = sorted(RUNTIME_DIR.glob("screen-*.jpg"), key=lambda p: p.stat().st_mtime)
        for p in files[:-keep]:
            p.unlink(missing_ok=True)

    # ---- pen ------------------------------------------------------------------------------

    def overlay(self):
        with self._olock:
            if self._overlay is None and self._overlay_factory:
                self._overlay = self._overlay_factory()
            return self._overlay

    def draw(self, items: list[dict], seconds: float = 8, replace: bool = True) -> dict:
        ov = self.overlay()
        if ov is None:
            raise DeskError(tr("the overlay is not available"))
        out = []
        for it in items:
            it = dict(it)
            m = self.monitor(it.pop("monitor", None))  # none given: where the user is looking
            if it.get("type") == "svg":  # default: the whole monitor, drawn in screenshot pixels
                box = {"x": 0, "y": 0, "w": m.w * m.scale, "h": m.h * m.scale}
                it.update({key: it[key] if it.get(key) is not None else v for key, v in box.items()})
                it["view"] = [it["w"], it["h"]]
            k = 1 / m.scale
            for ax, ay in (("x", "y"), ("x1", "y1"), ("x2", "y2")):
                if it.get(ax) is not None and it.get(ay) is not None:
                    it[ax], it[ay] = self.to_global(m, it[ax], it[ay])
            for d in ("w", "h", "r"):
                if it.get(d) is not None:
                    it[d] = float(it[d]) * k
            it["screen"] = m.name
            out.append(it)
        return ov.show(out, seconds=seconds, replace=replace)

    def clear(self) -> dict:
        ov = self.overlay()
        return ov.clear() if ov else {"ok": True}

    # ---- hands ----------------------------------------------------------------------------

    def _create_devices(self) -> None:
        try:
            x0, y0, x1, y1 = self.desktop
            self._ptr = UInput({
                e.EV_KEY: [e.BTN_LEFT, e.BTN_RIGHT, e.BTN_MIDDLE],
                e.EV_REL: [e.REL_WHEEL, e.REL_HWHEEL],
                e.EV_ABS: [(e.ABS_X, AbsInfo(0, x0, x1 - 1, 0, 0, 0)), (e.ABS_Y, AbsInfo(0, y0, y1 - 1, 0, 0, 0))],
            }, name="skylark-pointer")
            keys = sorted(c for c in range(1, 249) if c != e.KEY_RESERVED)
            self._kbd = UInput({e.EV_KEY: keys}, name="skylark-keys")
        except OSError as ex:
            log.error("uinput devices: %s", ex)

    def _need(self, dev):
        for _ in range(40):
            if dev() is not None:
                return dev()
            time.sleep(0.1)
        raise DeskError(tr("no uinput devices"))

    def _place(self, gx: float, gy: float, action: str) -> bool:
        """Put the pointer at a point despite the user's hand on the mouse. A click waits (up to
        2.5 s) until the mouse is still and lands exactly; scrolling is fine with the pointer nearby."""
        ptr = self._need(lambda: self._ptr)
        slack = 150 if action == "scroll" else 4
        end = time.monotonic() + 2.5
        while True:
            if action != "scroll":
                before = self.cursor_global()
                while time.monotonic() < end:
                    time.sleep(0.04)
                    now = self.cursor_global()
                    if before == now:
                        break
                    before = now
            # WHY the nudge: the kernel drops an absolute position equal to the device's last one, but
            # the user's own mouse may have moved the pointer away from it since.
            ptr.write(e.EV_ABS, e.ABS_X, round(gx) + 1)
            ptr.write(e.EV_ABS, e.ABS_Y, round(gy))
            ptr.syn()
            ptr.write(e.EV_ABS, e.ABS_X, round(gx))
            ptr.syn()
            time.sleep(0.03)
            pos = self.cursor_global()
            if pos is None or max(abs(pos[0] - gx), abs(pos[1] - gy)) <= slack:
                return True
            if time.monotonic() >= end:
                return False

    def pointer(self, action: str, monitor: str | None, x=None, y=None, amount: int = 3) -> dict:
        ptr = self._need(lambda: self._ptr)
        m = self.monitor(monitor)
        if x is None or y is None:
            raise DeskError("pointer: needs x and y")
        buttons = {"click": e.BTN_LEFT, "double_click": e.BTN_LEFT, "right_click": e.BTN_RIGHT,
                   "middle_click": e.BTN_MIDDLE}
        if action not in (*buttons, "move", "scroll"):
            raise DeskError(f"unknown action: {action}")
        gx, gy = self.to_global(m, x, y)
        with self._plock:
            if action in buttons:
                # WHY: show where the click lands without blocking mouse movement on overlay IPC.
                def _mark() -> None:
                    try:
                        self.draw([{"type": "cursor", "monitor": m.alias, "x": x, "y": y}], seconds=1.0, replace=False)
                    except Exception:  # noqa: BLE001
                        pass
                threading.Thread(target=_mark, daemon=True).start()
            if not self._place(gx, gy, action):
                return {"ok": False, "error": "the user keeps moving the mouse: nothing was clicked, try again"}
            if action == "scroll":
                n = int(amount or 3)
                for _ in range(abs(n)):
                    ptr.write(e.EV_REL, e.REL_WHEEL, -1 if n > 0 else 1)
                    ptr.syn()
                    time.sleep(0.01)
            elif action in buttons:
                btn = buttons[action]
                for _ in range(2 if action == "double_click" else 1):
                    ptr.write(e.EV_KEY, btn, 1)
                    ptr.syn()
                    time.sleep(0.015)
                    ptr.write(e.EV_KEY, btn, 0)
                    ptr.syn()
                    time.sleep(0.025)
            return {"ok": True}

    def combo(self, combo: str) -> dict:
        kbd = self._need(lambda: self._kbd)
        keys = layout.now()
        codes = [key_code(k, keys) for k in combo.replace(" ", "").split("+") if k] if combo.strip() != "+" else [e.KEY_EQUAL]
        if not codes:
            raise DeskError("empty shortcut")
        with self._plock:
            for c in codes:
                kbd.write(e.EV_KEY, c, 1)
                kbd.syn()
                time.sleep(0.008)
            for c in reversed(codes):
                kbd.write(e.EV_KEY, c, 0)
                kbd.syn()
                time.sleep(0.008)
        return {"ok": True}

    # ---- pages, windows, applications -------------------------------------------------------

    def _browser(self, name: str | None) -> browser.Browser | None:
        try:
            return browser.pick(name or self.cfg.browser)
        except ValueError as ex:
            raise DeskError(str(ex)) from ex

    def open_url(self, url: str, name: str | None = None) -> dict:
        """Open a URL in a new tab of the user's browser and bring the browser to the front."""
        u = url.strip()
        if not u.startswith(("http://", "https://", "file://", "about:")):
            raise DeskError(tr("not a valid address: {url}", url=url))
        b = self._browser(name)
        label = browser.open_url(u, b)
        log.info("open_url (%s): %s", label, u[:120])
        reply = {"ok": True, "url": u, "browser": label}
        if b:
            def front() -> None:
                time.sleep(0.15)
                try:
                    self.windows.raise_app((*b.desktop_ids, b.name, *b.commands))
                except KWinError as ex:
                    log.info("browser to front: %s", ex)
            threading.Thread(target=front, daemon=True, name="front").start()
        if self.cfg.browser_history and u.startswith("http") and not self.pages.knows_host(u):
            reply["note"] = ("The user has never visited this site. Fine if the address came from a search or the "
                             "user; if you guessed it, look the real one up with find_page.")
        return reply

    def find_page(self, query: str, limit: int = 5, open_best: bool = False, name: str | None = None) -> dict:
        """The user's own pages by name; with ``open_best`` opens the first one when it clearly wins."""
        found = self.pages.find(query, self.cfg.places, self.cfg.browser_history, limit)
        reply: dict = {"ok": True, "pages": found}
        # WHY the same site is no rival: its other pages are the wrong section at worst, one click away.
        site = lambda u: browser.urlsplit(u).hostname  # noqa: E731
        rival = next((p for p in found[1:] if site(p["url"]) != site(found[0]["url"])), None)
        if open_best and found and found[0]["score"] >= 0.85 and (
                rival is None or found[0]["score"] - rival["score"] >= 0.1):
            reply["opened"] = self.open_url(found[0]["url"], name)
        return reply

    def _window_info(self, w: dict) -> dict:
        m = next((m for m in self.monitors.values() if m.name == w["screen"]), None)
        out = {"id": w["id"], "app": w["app"], "title": w["title"][:120], "monitor": m.alias if m else w["screen"],
               "state": [s for s in ("active", "minimized", "maximized", "fullscreen") if w[s]]}
        if m:
            out |= {"x": round((w["x"] - m.x) * m.scale), "y": round((w["y"] - m.y) * m.scale),
                    "w": round(w["w"] * m.scale), "h": round(w["h"] * m.scale)}
        return out

    def window_list(self) -> dict:
        return {"ok": True, "windows": [self._window_info(w) for w in self.windows.list()]}

    def window(self, query: str, action: str = "focus", monitor: str | None = None) -> dict:
        """Do ``action`` with the window that best answers ``query`` ("active" = the current one)."""
        if action not in WINDOW_ACTIONS:
            raise DeskError(f"unknown window action: {action}")
        if action == "move" and not monitor:
            raise DeskError("move: name a monitor")
        found = ([w for w in self.windows.list() if w["active"]] if query.strip().lower() == "active"
                 else self.windows.find(query))
        if not found:
            titles = "; ".join(f"{w['app']}: {w['title'][:40]}" for w in self.windows.list()[:12])
            raise DeskError(tr("there is no window “{name}”. Open: {names}", name=query, names=titles or '–'))
        after = self.windows.act(found[0]["id"], action, self.monitor(monitor).name if monitor else None)
        log.info("window %s: %s (%s)", action, found[0]["app"], monitor or "-")
        return {"ok": True, "window": self._window_info(after) if after else None,
                "others": [self._window_info(w) for w in found[1:4]]}

    def open_app(self, query: str, monitor: str | None = None, new: bool = False, wait: float = 8.0) -> dict:
        """Show an application: its open window when it has one, else start it and wait for the window."""
        screen = self.monitor(monitor).name if monitor else None
        if words(query) in (["przegladarka"], ["browser"], ["web", "browser"]):
            b = self._browser(None)
            query = b.label if b else query
        found = find_apps(query, self.cfg.user_language, self.cfg.ui)
        if not found:
            raise DeskError(tr("there is no application “{name}”", name=query))
        app = found[0][1]
        names = (app.id, app.wm_class)
        running = [] if new else self.windows.of_app(names)
        w = running[0] if running else self.windows.launch(app, wait)
        reply = {"ok": True, "app": app.name, "was_running": bool(running),
                 "similar": [a.name for s, a in found[1:4] if found[0][0] - s < 0.15]}
        if w is None:
            return {**reply, "window": None}
        after = self.windows.act(w["id"], "move" if screen else "focus", screen)
        return {**reply, "window": self._window_info(after or w)}

    # ---- confirmation ---------------------------------------------------------------------

    @property
    def confirm_pending(self) -> bool:
        return self._confirm is not None

    def answer(self, text: str, free: bool = False) -> bool:
        """A dictated answer to a pending confirmation. True if it was one (then don't type or send it).

        ``free``: the user is talking to the assistant that asked, so anything else they say is an
        answer too: a "no" with their words. Otherwise only a short yes or no counts."""
        c = self._confirm
        if c is None or not text.strip():
            return False
        verdict = yes_or_no(text, self.cfg.user_language)
        if not free and (verdict is None or len(text.split()) > 4):
            return False
        c["answer"], c["said"] = verdict or "no", text.strip()
        c["event"].set()
        return True

    def refuse(self) -> None:
        """A pending question is answered with no (the user said stop)."""
        c = self._confirm
        if c is not None:
            c["answer"] = "no"
            c["event"].set()

    def confirm(self, question: str, timeout: float = 30, detail: str = "") -> dict:
        """Ask on the screen and aloud. ``detail`` (a command, a message) is shown, not spoken."""
        shown = f"{question}\n\n{detail}" if detail else question
        if self._confirm is not None:
            raise DeskError("already waiting for another confirmation")
        c = {"event": threading.Event(), "answer": None, "nid": None, "said": None}
        self._confirm = c
        try:
            try:
                self.draw([{"type": "text", "monitor": None,
                            "text": f"{shown}\n\n{tr('Yes / No: say it with the button or click it in the notification')}"}],
                          seconds=timeout)
            except Exception:  # noqa: BLE001
                pass
            self.say(question, False)

            def ask() -> None:
                try:
                    p = subprocess.Popen(
                        ["notify-send", "-p", "--wait", "-a", NAME, "-i", ICON, "-u", "critical", "-t", str(int(timeout * 1000)),
                         "-A", f"yes={tr('Yes')}", "-A", f"no={tr('No')}", tr("The assistant asks"), shown],
                        stdout=subprocess.PIPE, text=True)
                    assert p.stdout
                    c["nid"] = (p.stdout.readline() or "").strip()
                    act = (p.stdout.readline() or "").strip()
                    p.wait()
                    if act in ("yes", "no") and not c["event"].is_set():
                        c["answer"] = act
                        c["event"].set()
                except OSError:
                    pass

            threading.Thread(target=ask, daemon=True, name="confirm").start()
            c["event"].wait(timeout)
            answer = c["answer"] or "timeout"
        finally:
            self._confirm = None
            if c.get("nid"):
                subprocess.run(["gdbus", "call", "--session", "--dest", "org.freedesktop.Notifications",
                                "--object-path", "/org/freedesktop/Notifications", "--method",
                                "org.freedesktop.Notifications.CloseNotification", c["nid"]],
                               capture_output=True, timeout=5)
            try:
                self.clear()
            except Exception:  # noqa: BLE001
                pass
        log.info("confirm %r -> %s", question[:60], answer)
        return {"ok": True, "answer": answer, "said": c["said"]}

    def close(self) -> None:
        for dev in (self._ptr, self._kbd):
            if dev is not None:
                dev.close()
        if self._overlay is not None:
            try:
                self._overlay.close()
            except Exception:  # noqa: BLE001
                pass
