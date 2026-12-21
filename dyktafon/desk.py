"""The assistant's eyes and hands on the desktop (KDE Plasma, Wayland).

- eyes: screenshots of a monitor (Spectacle, no dialogs), the cursor position (a KWin script
  that calls back over D-Bus: ~3 ms);
- pen: the drawing overlay (overlay.py, a separate layer-shell process);
- hands: an absolute pointer and a keyboard on /dev/uinput;
- confirmation: a question shown, spoken and answered with a notification button or by voice.

Coordinates in the API are pixels of the latest screenshot of a monitor ("left"/"right"),
as the agent sees them. Only the monitors in ``desk_screens`` exist here (the TV is ignored).
"""

from __future__ import annotations

import logging
import os
import shutil
import subprocess
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

from evdev import AbsInfo, UInput, ecodes as e
from PyQt6.QtCore import QObject, pyqtClassInfo, pyqtSlot
from PyQt6.QtDBus import QDBusConnection, QDBusMessage, QDBusUnixFileDescriptor
from PyQt6.QtGui import QGuiApplication

from .config import RUNTIME_DIR, STATE_DIR

log = logging.getLogger("dyktafon.desk")

DBUS_SERVICE = "pl.karpiq.Dyktafon"
DBUS_IFACE = "pl.karpiq.Dyktafon"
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
KWIN_SCRIPT = f"""
var p = workspace.cursorPos;
callDBus("{DBUS_SERVICE}", "/", "{DBUS_IFACE}", "Cursor", p.x, p.y);
"""


@dataclass
class Monitor:
    alias: str  # "left" / "right"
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


@pyqtClassInfo("D-Bus Interface", DBUS_IFACE)
class _CursorSink(QObject):
    def __init__(self) -> None:
        super().__init__()
        self.pos: tuple[int, int] | None = None
        self.event = threading.Event()

    @pyqtSlot(int, int)
    def Cursor(self, x: int, y: int) -> None:  # noqa: N802 - D-Bus method name
        self.pos = (x, y)
        self.event.set()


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
YES = ("tak", "jasne", "ok", "okej", "dobra", "zgoda", "potwierdzam", "wyślij", "rób", "yes")
NO = ("nie", "stop", "anuluj", "czekaj", "wstrzymaj", "no")


def key_code(name: str) -> int:
    n = name.strip().lower()
    if n in KEY_NAMES:
        return KEY_NAMES[n]
    if len(n) == 1 and (n.isalnum()):
        return getattr(e, f"KEY_{n.upper()}")
    if n.startswith("f") and n[1:].isdigit() and 1 <= int(n[1:]) <= 24:
        return getattr(e, f"KEY_F{int(n[1:])}")
    code = getattr(e, f"KEY_{n.upper()}", None)
    if isinstance(code, int):
        return code
    raise DeskError(f"nieznany klawisz: {name}")


class Desk:
    def __init__(self, screens: list[str], say=None, overlay_factory=None) -> None:
        """``say(text, wait)`` speaks; ``overlay_factory()`` returns an overlay client. Main thread."""
        self.screen_names = screens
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
        self._sink = _CursorSink()
        bus = QDBusConnection.sessionBus()
        self._dbus_ok = bus.registerService(DBUS_SERVICE) and bus.registerObject(
            "/", self._sink, QDBusConnection.RegisterOption.ExportAllSlots)
        if not self._dbus_ok:
            log.warning("D-Bus %s not registered: no cursor position", DBUS_SERVICE)
        RUNTIME_DIR.mkdir(parents=True, exist_ok=True)
        self._script = RUNTIME_DIR / "cursor.js"
        self._script.write_text(KWIN_SCRIPT)
        self._clock = threading.Lock()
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

    # ---- screens and coordinates ----------------------------------------------------------

    def _read_screens(self) -> None:
        mons: dict[str, Monitor] = {}
        boxes = []
        app = QGuiApplication.instance()
        for s in (app.screens() if app else []):
            g = s.geometry()
            boxes.append((g.x(), g.y(), g.x() + g.width(), g.y() + g.height()))
            if s.name() in self.screen_names:
                mons[s.name()] = Monitor("", s.name(), g.x(), g.y(), g.width(), g.height())
        ordered = sorted(mons.values(), key=lambda m: (m.x, m.y))
        aliases = ["left", "right"] if len(ordered) == 2 else [f"screen{i + 1}" for i in range(len(ordered))]
        if len(ordered) == 1:
            aliases = ["left"]
        self.monitors = {}
        for m, a in zip(ordered, aliases):
            m.alias = a
            self.monitors[a] = m
        if boxes:
            self.desktop = (min(b[0] for b in boxes), min(b[1] for b in boxes),
                            max(b[2] for b in boxes), max(b[3] for b in boxes))
        log.info("desk monitors: %s", ", ".join(f"{a}={m.name} {m.w}x{m.h}+{m.x}+{m.y}" for a, m in self.monitors.items()))

    def monitor(self, alias: str | None) -> Monitor:
        alias = (alias or "").strip()
        for m in self.monitors.values():
            if alias in (m.alias, m.name):
                return m
        raise DeskError(f"nieznany monitor {alias!r}: dostępne {', '.join(self.monitors)}")

    def to_global(self, m: Monitor, x: float, y: float) -> tuple[float, float]:
        x = min(max(float(x), 0), m.w * m.scale - 1)
        y = min(max(float(y), 0), m.h * m.scale - 1)
        return m.x + x / m.scale, m.y + y / m.scale

    def to_image(self, gx: float, gy: float) -> tuple[Monitor, int, int] | None:
        for m in self.monitors.values():
            if m.contains(gx, gy):
                return m, round((gx - m.x) * m.scale), round((gy - m.y) * m.scale)
        return None

    # ---- eyes -----------------------------------------------------------------------------

    def cursor_global(self) -> tuple[int, int] | None:
        """The pointer in global logical coordinates, via a one-shot KWin script."""
        if not self._dbus_ok:
            return None
        with self._clock:
            self._sink.event.clear()
            bus = QDBusConnection.sessionBus()
            name = "dyktafon-cursor"
            stale = QDBusMessage.createMethodCall("org.kde.KWin", "/Scripting", "org.kde.kwin.Scripting", "unloadScript")
            stale.setArguments([name])
            bus.call(stale)  # a leftover from a crash would make loadScript fail
            msg =QDBusMessage.createMethodCall("org.kde.KWin", "/Scripting", "org.kde.kwin.Scripting", "loadScript")
            msg.setArguments([str(self._script), name])
            r = bus.call(msg)
            try:
                sid = int(r.arguments()[0])
            except (IndexError, TypeError, ValueError):
                return None
            run = QDBusMessage.createMethodCall("org.kde.KWin", f"/Scripting/Script{sid}", "org.kde.kwin.Script", "run")
            bus.call(run)
            got = self._sink.event.wait(1.0)
            un = QDBusMessage.createMethodCall("org.kde.KWin", "/Scripting", "org.kde.kwin.Scripting", "unloadScript")
            un.setArguments([name])
            bus.call(un)
            return self._sink.pos if got else None

    def cursor(self) -> dict:
        pos = self.cursor_global()
        if pos is None:
            return {"ok": True, "monitor": None, "x": None, "y": None, "note": "pozycja kursora nieznana"}
        hit = self.to_image(*pos)
        if hit is None:
            return {"ok": True, "monitor": None, "x": None, "y": None, "note": "kursor na pomijanym ekranie (TV)"}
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

    def _capture_spectacle(self, targets: list[Monitor], single: bool) -> dict[str, "Image.Image"]:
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
            targets = [hit[0]] if hit else [self.monitor("left")]
        elif which == "both":
            targets = list(self.monitors.values())
        else:
            targets = [self.monitor(which)]
        self._shot_n += 1
        shot_n = self._shot_n
        try:
            images = {m.alias: self._capture_kwin(m.name) for m in targets}
            via = "kwin"
        except Exception as ex:  # noqa: BLE001
            log.warning("kwin screenshot fallback to spectacle: %s", ex)
            single = len(targets) == 1 and hit is not None and targets[0] is hit[0]
            images = self._capture_spectacle(targets, single)
            via = "spectacle"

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
                "note": "Współrzędne dla pozostałych narzędzi: piksele tego obrazu + nazwa monitora."}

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
            raise DeskError("nakładka niedostępna")
        out = []
        for it in items:
            it = dict(it)
            mon = it.pop("monitor", None)
            if not mon:  # WHY: a bubble with no monitor goes where the user is looking
                mon = self.cursor().get("monitor") or "left"
            m = self.monitor(mon)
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
            }, name="dyktafon-pointer")
            keys = sorted(c for c in range(1, 249) if c != e.KEY_RESERVED)
            self._kbd = UInput({e.EV_KEY: keys}, name="dyktafon-keys")
        except OSError as ex:
            log.error("uinput devices: %s", ex)

    def _need(self, dev):
        for _ in range(40):
            if dev() is not None:
                return dev()
            time.sleep(0.1)
        raise DeskError("brak urządzeń uinput")

    def pointer(self, action: str, monitor: str | None, x=None, y=None, amount: int = 3) -> dict:
        ptr = self._need(lambda: self._ptr)
        m = self.monitor(monitor or "left")
        if x is None or y is None:
            raise DeskError("pointer: potrzebne x i y")
        gx, gy = self.to_global(m, x, y)
        with self._plock:
            if action in ("click", "double_click", "right_click", "middle_click"):
                # WHY: show where the click lands without blocking mouse movement on overlay IPC.
                def _mark() -> None:
                    try:
                        self.draw([{"type": "cursor", "monitor": m.alias, "x": x, "y": y}], seconds=1.0, replace=False)
                    except Exception:  # noqa: BLE001
                        pass
                threading.Thread(target=_mark, daemon=True).start()
            ptr.write(e.EV_ABS, e.ABS_X, round(gx))
            ptr.write(e.EV_ABS, e.ABS_Y, round(gy))
            ptr.syn()
            time.sleep(0.03)
            pos = self.cursor_global()
            if pos and (abs(pos[0] - gx) > 4 or abs(pos[1] - gy) > 4):
                return {"ok": False, "error": "użytkownik przejął mysz: przerwano"}
            if action == "move":
                return {"ok": True}
            if action == "scroll":
                n = int(amount or 3)
                for _ in range(abs(n)):
                    ptr.write(e.EV_REL, e.REL_WHEEL, -1 if n > 0 else 1)
                    ptr.syn()
                    time.sleep(0.01)
                return {"ok": True}
            btn = {"click": e.BTN_LEFT, "double_click": e.BTN_LEFT, "right_click": e.BTN_RIGHT,
                   "middle_click": e.BTN_MIDDLE}.get(action)
            if btn is None:
                raise DeskError(f"nieznana akcja: {action}")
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
        codes = [key_code(k) for k in combo.replace(" ", "").split("+") if k] if combo.strip() != "+" else [e.KEY_EQUAL]
        if not codes:
            raise DeskError("pusty skrót")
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

    def open_url(self, url: str) -> dict:
        """Open a URL directly in the user's running Firefox (or default browser), ~15 ms."""
        u = url.strip()
        if not u or not any(u.startswith(p) for p in ("http://", "https://", "file://", "about:")):
            raise DeskError(f"niepoprawny URL: {url!r}")
        ff = shutil.which("firefox")
        cmd = [ff, "--new-tab", u] if ff else ["xdg-open", u]
        subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        log.info("open_url: %s", u[:120])
        return {"ok": True, "url": u, "browser": "firefox" if ff else "xdg-open"}

    # ---- confirmation ---------------------------------------------------------------------

    @property
    def confirm_pending(self) -> bool:
        return self._confirm is not None

    def answer(self, text: str) -> bool:
        """A dictated answer to a pending confirmation. True if it was one (then don't type it)."""
        c = self._confirm
        if c is None:
            return False
        words = "".join(ch if ch.isalnum() or ch.isspace() else " " for ch in text.lower()).split()
        if not words:
            return False
        if words[0] in YES:
            c["answer"] = "yes"
        elif words[0] in NO:
            c["answer"] = "no"
        else:
            return False
        c["event"].set()
        return True

    def confirm(self, question: str, timeout: float = 30) -> dict:
        if self._confirm is not None:
            raise DeskError("już czekam na inne potwierdzenie")
        c = {"event": threading.Event(), "answer": None, "nid": None}
        self._confirm = c
        try:
            try:
                self.draw([{"type": "text", "monitor": (self.cursor().get("monitor") or "left"),
                            "text": f"{question}\n\nTak / Nie: powiedz przyciskiem albo kliknij w powiadomieniu"}],
                          seconds=timeout)
            except Exception:  # noqa: BLE001
                pass
            self.say(question, False)

            def ask() -> None:
                try:
                    p = subprocess.Popen(
                        ["notify-send", "-p", "--wait", "-a", "Dyktafon", "-u", "critical", "-t", str(int(timeout * 1000)),
                         "-A", "yes=Tak", "-A", "no=Nie", "Asystent pyta", question],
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
        return {"ok": True, "answer": answer}

    def close(self) -> None:
        for dev in (self._ptr, self._kbd):
            if dev is not None:
                dev.close()
        if self._overlay is not None:
            try:
                self._overlay.close()
            except Exception:  # noqa: BLE001
                pass
