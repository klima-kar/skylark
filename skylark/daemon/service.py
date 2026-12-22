"""The skylark daemon: tray icon, control socket, record -> transcribe -> type."""

from __future__ import annotations

import json
import logging
import os
import re
import queue
import shutil
import socket
import subprocess
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

import numpy as np
from PyQt6.QtCore import QObject, QTimer, pyqtSignal
from PyQt6.QtGui import QAction, QGuiApplication, QIcon, QPalette
from PyQt6.QtWidgets import QApplication, QMenu, QSystemTrayIcon

from skylark import paths
from skylark import config
from skylark.desktop import safety as gate
from skylark import icons
from skylark.input import modifiers as keys
from skylark.assistant import t3
from skylark.desktop.accessibility import Controls, ControlsError
from skylark.speech.audio import RATE, Recorder, Sounds
from skylark.speech.backend import IO_DIR, Backend, WorkerError
from skylark.brand import ICON, NAME
from skylark.desktop.desk import Desk, DeskError
from skylark.desktop.hands import Hands, Refused
from skylark.desktop.hud import Hud
from skylark.i18n import current, into, tr, tr_in
from skylark.desktop.kwin import KWinError
from skylark.assistant.later import Later, Routines
from skylark.commands.runner import Local
from skylark.input.shortcuts import Shortcuts
from skylark.voice.speaker import Speaker, first_paragraph
from skylark.assistant.turns import Turns, wants_answer
from skylark.input.typer import Typer

log = logging.getLogger("skylark")

HISTORY_KEEP = 50
ASSISTANT_STATE = paths.STATE_DIR / "assistant.json"  # the last assistant thread (Shift continues it)
HISTORY_MENU = 10


# Desktop commands refused while the screen is locked.
LOCKED_OUT = {"screen", "open_url", "window", "open_app", "pointer", "keys", "act", "confirm", "controls", "click_on"}


@dataclass
class Job:
    audio: np.ndarray
    seconds: float
    session: "Session"
    final: bool  # the rest after release (the session ends with it)
    queued: float = field(default_factory=time.monotonic)


@dataclass
class Session:
    """One press-to-release recording; its phrases share context and one history entry."""

    id: int
    texts: list[str] = field(default_factory=list)
    started: float = field(default_factory=time.time)
    seconds: float = 0.0
    clip: str | None = None
    backends: set[str] = field(default_factory=set)
    models: set[str] = field(default_factory=set)
    ms: int = 0
    errors: list[str] = field(default_factory=list)
    dropped: list[str] = field(default_factory=list)
    first_text_after: float | None = None  # s from release until the last phrase was typed
    # Text for the T3 voice assistant instead of the cursor: "new" (Ctrl) = new thread,
    # "continue" (Shift) = the last assistant thread. None = type it.
    assistant: str | None = None
    answered: bool = False  # it answered a confirmation instead of being typed
    shortcut: bool = False  # started with a keyboard shortcut, whose modifiers are held while it runs

    @property
    def text(self) -> str:
        return " ".join(t for t in self.texts if t)


def load_audio(path: str) -> np.ndarray:
    """A mono WAV (any rate) or raw float32 at 16 kHz -> float32 16 kHz."""
    import wave

    if path.endswith(".f32"):
        return np.fromfile(path, dtype=np.float32)
    with wave.open(path) as w:
        width, rate, ch = w.getsampwidth(), w.getframerate(), w.getnchannels()
        raw = w.readframes(w.getnframes())
    dtype = {1: np.uint8, 2: np.int16, 4: np.int32}[width]
    a = np.frombuffer(raw, dtype=dtype).astype(np.float32)
    a = (a - 128) / 128 if width == 1 else a / float(2 ** (8 * width - 1))
    a = a.reshape(-1, ch).mean(axis=1)
    if rate != RATE:
        n = int(len(a) * RATE / rate)
        a = np.interp(np.linspace(0, len(a) - 1, n), np.arange(len(a)), a)
    return a.astype(np.float32)


class Bridge(QObject):
    """Signals that carry work from other threads to the Qt thread."""

    command = pyqtSignal(dict)
    changed = pyqtSignal()
    notify = pyqtSignal(str, str)
    level = pyqtSignal(float)
    limit = pyqtSignal()
    done = pyqtSignal(dict)


DESK_COMMANDS = {"screen", "cursor", "overlay", "speak", "pointer", "keys", "confirm", "open_url", "act",
                 "monitors", "find_page", "windows", "window", "open_app", "controls", "click_on",
                 "remember", "routine", "remind", "notify_when_done"}
ROUTINE_ACTIONS = ("open_app", "window", "open_url", "find_page", "volume", "say", "wait", "keys", "type", "click_on")


class Daemon:
    def __init__(self, app: QApplication) -> None:
        self.app = app
        self.cfg, cfg_err = config.load()
        self.bridge = Bridge()
        self.bridge.command.connect(self.on_command)
        self.bridge.changed.connect(self.refresh)
        self.bridge.notify.connect(self.show_message)
        self.bridge.level.connect(self._on_level)
        self.bridge.limit.connect(lambda: self.release(time.time(), reason="limit"))
        self.bridge.done.connect(self.on_done)

        self.sounds = Sounds(paths.STATE_DIR / "sounds", self.cfg.sound_volume)
        self.typer = Typer()
        self.speaker = Speaker(Path(self.cfg.tts_python).expanduser(), self.cfg.voice_path)
        if self.cfg.tts_enabled:
            threading.Thread(target=self.speaker.warm, daemon=True, name="tts-warm").start()
        self.backend = Backend(self.cfg, self.bridge.changed.emit, self.bridge.notify.emit)
        self.desk = Desk(self.cfg, say=self._say_now, overlay_factory=self._make_overlay)
        self.controls = Controls()
        if self.cfg.accessibility:
            threading.Thread(target=self.controls.warm, daemon=True, name="a11y-warm").start()
        self.hands = Hands(self.desk, self.typer, self.controls, self.cfg, busy=self._hands_off,
                           said=lambda: turn.said if (turn := self.turns.running()) else "")
        self.hud = Hud(self.desk.overlay, lambda: self.desk.current_monitor().name,
                       lambda: self.cfg.hud and not self.desk.locked())
        self.turns = Turns(self._ask_user, gate.risky_shell, lambda turn, step: self.hud.show(step, turn.said))
        self.turns.granted = self.hands.use_grant
        self.routines = Routines(paths.CONFIG_DIR / "routines.json")
        self.later = Later(paths.STATE_DIR / "later.json", self._reminder, self._thread_done, self._show_thread,
                           quiet=lambda: bool(self.recorder or self.speaker.speaking or self.desk.locked()))
        self.local = Local(self.desk, self.hands, self.cfg, self)
        self._meanwhile: list[tuple[float, str]] = []  # done by local commands: the assistant should know
        self.esc = keys.EscWatch(lambda: bool(self.speaker.speaking or self.turns.running()), self.stop_all)

        self.recorder: Recorder | None = None
        self.last_release_t = 0.0
        self.level = 0.0
        self.phase = 0.0
        self.paused = False
        self.session_n = 0
        self.pending = 0  # jobs queued or in progress
        self._plock = threading.Lock()
        self._starting_new = 0
        self._stops = 0
        self.stage = ""  # "" | "transcribing" | "typing"
        self.error_until = 0.0
        self.last: dict | None = None
        self.history: list[dict] = self._load_history()
        self.jobs: queue.Queue[Job] = queue.Queue()
        threading.Thread(target=self._process, daemon=True, name="jobs").start()

        self.tray = QSystemTrayIcon()
        self.tray.activated.connect(self.on_activated)
        self.menu = QMenu()
        self.menu.aboutToShow.connect(self.build_menu)
        self.tray.setContextMenu(self.menu)
        self.build_menu()
        self.anim = QTimer()
        self.anim.setInterval(50)
        self.anim.timeout.connect(self.tick)
        self.slow = QTimer()
        self.slow.setInterval(15000)
        self.slow.timeout.connect(self.refresh)
        self.slow.start()
        # WHY: rescanning keyboards takes ~100 ms: keep it off the press path.
        threading.Thread(target=keys.refresh, daemon=True, name="keys").start()
        self.keys_timer = QTimer()
        self.keys_timer.setInterval(120_000)
        self.keys_timer.timeout.connect(lambda: threading.Thread(target=keys.refresh, daemon=True).start())
        self.keys_timer.start()
        self.refresh()
        self.tray.show()
        self.shortcuts = Shortcuts()
        self.shortcuts.pressed.connect(self.shortcut_pressed)
        self.shortcuts.released.connect(self.shortcut_released)
        self._apply_shortcuts()
        self._serve()
        if cfg_err:
            self.show_message(f"{NAME}: {tr('settings')}", cfg_err)
        log.info("skylark ready (socket %s)", paths.SOCKET)

    # ---- control socket ------------------------------------------------------------------

    def _serve(self) -> None:
        paths.RUNTIME_DIR.mkdir(parents=True, exist_ok=True)
        try:
            paths.SOCKET.unlink()
        except FileNotFoundError:
            pass
        srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        srv.bind(str(paths.SOCKET))
        os.chmod(paths.SOCKET, 0o600)
        srv.listen(8)

        def handle(conn: socket.socket) -> None:
            with conn:
                try:
                    line = conn.makefile("r").readline()
                    msg = json.loads(line)
                except (OSError, ValueError):
                    return
                cmd = msg.get("cmd")
                if cmd == "status":
                    reply = self.status_dict()
                elif cmd == "transcribe":
                    reply = self.transcribe_file(msg.get("path", ""), bool(msg.get("assistant")))
                elif cmd in DESK_COMMANDS:
                    reply = self.desk_command(msg)
                elif cmd == "hook":
                    try:
                        reply = {"ok": True, "reply": self.turns.hook(msg)}
                    except Exception as ex:  # noqa: BLE001 - never in the way of a turn
                        log.exception("hook")
                        reply = {"ok": False, "error": str(ex)}
                else:
                    self.bridge.command.emit(msg)
                    reply = {"ok": True}
                try:
                    conn.sendall((json.dumps(reply, ensure_ascii=False) + "\n").encode())
                except OSError:
                    pass

        def loop() -> None:
            while True:
                conn, _ = srv.accept()
                # WHY: a confirmation waits for the user up to a minute; press/release must not queue behind it
                threading.Thread(target=handle, args=(conn,), daemon=True, name="conn").start()

        threading.Thread(target=loop, daemon=True, name="socket").start()

    # ---- the assistant's eyes, pen and hands (desk.py; used by mcp_server.py) ----------------

    def desk_command(self, msg: dict) -> dict:
        cmd = msg.get("cmd")
        if refused := self.turns.tool(str(cmd), msg):
            return {"ok": False, "error": refused}
        try:
            if cmd in ("screen", "cursor") and not self.cfg.screen_share:
                return {"ok": False, "error": "the user has switched the screen view off (settings, Screen and privacy)"}
            # WHY: on the lock screen keys land in the password field, and screenshots are black.
            if cmd in LOCKED_OUT and self.desk.locked():
                return {"ok": False, "error": "the screen is locked: the user has to unlock it first"}
            if cmd == "screen":
                return self.desk.screenshot(str(msg.get("monitor") or "cursor"))
            if cmd == "cursor":
                return self.desk.cursor()
            if cmd == "overlay":
                if msg.get("clear"):
                    return self.desk.clear()
                return self.desk.draw(list(msg.get("items") or []), float(msg.get("seconds", 8)),
                                      bool(msg.get("replace", True)))
            if cmd == "speak":
                text = str(msg.get("text") or "").strip()
                if not text:
                    return {"ok": False, "error": "empty text"}
                self._show_reply(text)
                if turn := self.turns.running():
                    turn.spoke = self.hud.shown
                if not self.cfg.tts_enabled:
                    return {"ok": True, "muted": True}
                self._say_now(text, bool(msg.get("wait")), after=True)
                return {"ok": True}
            if cmd == "open_url":
                return self._maybe_look_after(self.desk.open_url(str(msg.get("url") or ""), msg.get("browser")), msg)
            if cmd == "monitors":
                return self.desk.monitor_list()
            if cmd == "find_page":
                return self.desk.find_page(str(msg.get("query") or ""), int(msg.get("limit") or 5),
                                           bool(msg.get("open")), msg.get("browser"))
            if cmd == "windows":
                return self.desk.window_list()
            if cmd == "window":
                res = self.desk.window(str(msg.get("query") or ""), str(msg.get("action") or "focus"), msg.get("monitor"))
                return self._maybe_look_after(res, msg)
            if cmd == "open_app":
                res = self.desk.open_app(str(msg.get("query") or ""), msg.get("monitor"), bool(msg.get("new")))
                return self._maybe_look_after(res, msg)
            if cmd in ("pointer", "keys", "act", "click_on"):
                steps = (list(msg.get("steps") or []) if cmd == "act" else
                         [{**msg, "action": "click_on"}] if cmd == "click_on" else
                         [{**msg, "action": str(msg.get("action") or "click")}] if cmd == "pointer" else
                         [{**msg, "action": "keys" if msg.get("combo") else "type"}])
                return self._maybe_look_after(self.hands.act(steps), msg)
            if cmd == "controls":
                return self.hands.list_controls(msg.get("window"), msg.get("query"), int(msg.get("limit") or 80))
            if cmd in ("remember", "routine", "remind", "notify_when_done"):
                return getattr(self, f"_cmd_{cmd}")(msg)
            if cmd == "confirm":
                res = self.desk.confirm(str(msg.get("text") or tr("May I?")), float(msg.get("timeout") or 30))
                if res["answer"] == "yes":
                    self.hands.grant()
                return res
        except (DeskError, KWinError, Refused, ControlsError) as ex:
            return {"ok": False, "error": str(ex)}
        except Exception as ex:  # noqa: BLE001
            log.exception("desk %s", cmd)
            return {"ok": False, "error": f"{type(ex).__name__}: {ex}"}
        return {"ok": False, "error": f"unknown command {cmd}"}

    def _maybe_look_after(self, res: dict, msg: dict) -> dict:
        look = msg.get("look_after")
        if res.get("ok") and look and self.cfg.screen_share:
            delay = min(max(float(msg.get("look_delay", 0.15)), 0.0), 5.0)
            if delay > 0:
                time.sleep(delay)
            shot = self.desk.screenshot(str(look))
            res = {**res, "shots": shot.get("shots"), "cursor": shot.get("cursor"), "note": shot.get("note")}
        return res

    def _hands_off(self) -> str | None:
        """Why the assistant may not touch the mouse and keyboard now."""
        if self.recorder:
            return "the user is speaking right now: interrupted, try again in a moment"
        if self.desk.confirm_pending:
            return "waiting for the user's answer to a question: no clicking or typing until then"
        return None

    def _ask_user(self, question: str, detail: str = "") -> dict:
        if self.desk.locked():  # nobody there to answer
            return {"answer": "timeout", "said": None}
        try:
            return self.desk.confirm(question, 30, detail=detail[:300])
        except DeskError:
            return {"answer": "no", "said": None}

    # ---- memory, routines, reminders, threads ------------------------------------------------------

    @property
    def memory_file(self) -> Path:
        return Path(self.cfg.assistant_project).expanduser() / "MEMORY.local.md"

    def _cmd_remember(self, msg: dict) -> dict:
        """One fact a line in the assistant's memory, which every new thread reads."""
        text = " ".join(str(msg.get("text") or "").split())
        if not text:
            return {"ok": False, "error": "empty text"}
        try:
            lines = self.memory_file.read_text(encoding="utf-8").splitlines()
        except OSError:
            lines = ["# What the user asked to remember", ""]
        if msg.get("forget"):
            kept = [ln for ln in lines if not (ln.startswith("- ") and text.lower() in ln.lower())]
            if len(kept) == len(lines):
                return {"ok": False, "error": "that is not in the memory. There is: " + "; ".join(ln[2:] for ln in lines if ln.startswith("- "))}
            removed, lines = [ln[2:] for ln in lines if ln not in kept], kept
        else:
            removed = []
            if f"- {text}" not in lines:
                lines.append(f"- {text}")
        self.memory_file.write_text("\n".join(lines) + "\n", encoding="utf-8")
        return {"ok": True, "removed": removed, "count": sum(ln.startswith("- ") for ln in lines)}

    def _cmd_routine(self, msg: dict) -> dict:
        op, name = str(msg.get("op") or "list"), str(msg.get("name") or "").strip()
        if op == "list":
            return {"ok": True, "routines": self.routines.all()}
        if not name:
            return {"ok": False, "error": "give the routine's name"}
        if op == "run":
            known = next((k for k in self.routines.all() if k.lower() == name.lower()), None)
            if known is None:
                return {"ok": False, "error": tr("there is no routine “{name}”. There are: {names}", name=name, names=", ".join(self.routines.all()) or "–")}
            failed = self.run_routine(known)
            return {"ok": not failed, "error": tr("this failed: {what}", what="; ".join(failed))}
        if op == "delete":
            return {"ok": self.routines.delete(name), "error": tr("there is no routine “{name}”", name=name)}
        if op != "save":
            return {"ok": False, "error": f"unknown operation: {op}"}
        steps = list(msg.get("steps") or [])
        if msg.get("from_windows"):
            steps = [*self._windows_as_steps(), *steps]
        bad = [st.get("action") for st in steps if st.get("action") not in ROUTINE_ACTIONS]
        if bad or not steps:
            return {"ok": False, "error": f"unknown steps: {bad}; possible: {', '.join(ROUTINE_ACTIONS)}" if bad else "a routine without steps"}
        return {"ok": True, "replaced": self.routines.save(name, steps), "steps": steps}

    def _windows_as_steps(self) -> list[dict]:
        """The applications open now, with their monitors, to open again later."""
        steps, seen = [], set()
        for w in reversed(self.desk.windows.list()):  # the lowest first: the same order on top of each other
            if not w["app"] or w["minimized"] or w["app"] in seen:
                continue
            seen.add(w["app"])
            m = next((m.alias for m in self.desk.monitors.values() if m.name == w["screen"]), None)
            state = next((a for a, k in (("fullscreen", "fullscreen"), ("maximize", "maximized")) if w[k]), None)
            steps.append({"action": "open_app", "app": w["app"], **({"monitor": m} if m else {}), **({"then": state} if state else {})})
        return steps

    def run_routine(self, name: str) -> list[str]:
        """Do the steps in order; what failed, in words. One failure does not stop the rest."""
        steps, failed = self.routines.all().get(name, []), []
        stops = self._stops
        for st in steps:
            if self._stops != stops:
                return [*failed, tr("interrupted")]
            act = str(st.get("action"))
            self.hud.show(name, " ".join(str(st[k]) for k in ("app", "window", "query", "url", "name", "text", "combo") if st.get(k))[:80])
            try:
                if act == "open_app":
                    r = self.desk.open_app(str(st.get("app") or ""), st.get("monitor"))
                    if st.get("then") and r.get("window"):
                        self.desk.window(r["window"]["id"], str(st["then"]))
                    if not r.get("window"):
                        failed.append(tr("{name} has not shown up yet", name=r['app']))
                elif act == "window":
                    self.desk.window(str(st.get("window") or "active"), str(st.get("do") or "focus"), st.get("monitor"))
                elif act == "find_page":
                    if not self.desk.find_page(str(st.get("query") or ""), open_best=True).get("opened"):
                        failed.append(tr("the page {name} was not found", name=st.get('query')))
                elif act == "volume":
                    self.local.run({"do": "volume", "level": int(st.get("level") or 40)})
                elif act == "say":
                    self._say_now(str(st.get("text") or ""), wait=True)
                else:
                    r = self.hands.act([st], by_user=True)
                    if not r["ok"]:
                        failed.append(r["error"])
            except (DeskError, KWinError, ValueError) as ex:
                failed.append(str(ex))
        return failed

    def _cmd_remind(self, msg: dict) -> dict:
        if msg.get("cancel"):
            return {"ok": True, "cancelled": self.later.cancel_reminders()}
        if msg.get("at"):
            try:
                at = datetime.fromisoformat(str(msg["at"])).timestamp()
            except ValueError:
                return {"ok": False, "error": "at: give the date and time like 2026-01-31T18:30"}
        else:
            at = time.time() + float(msg.get("seconds") or 0)
        if at <= time.time():
            return {"ok": False, "error": f"that time has passed (it is {datetime.now():%Y-%m-%d %H:%M} now)"}
        self.later.remind(at, str(msg.get("text") or ""))
        return {"ok": True, "at": f"{datetime.fromtimestamp(at):%Y-%m-%d %H:%M}"}

    def _cmd_notify_when_done(self, msg: dict) -> dict:
        try:
            item = self.later.watch(str(msg.get("thread") or ""), str(msg.get("title") or ""))
        except Exception as ex:  # noqa: BLE001
            return {"ok": False, "error": f"T3 does not know this thread here (only threads on this computer): {ex}"}
        return {"ok": True, "title": item["title"]}

    def _show_thread(self, thread_id: str) -> dict:
        t3_cmd, env = t3.command(self.cfg)
        r = subprocess.run([*t3_cmd, "thread", "show", "--json", "--messages", "4", thread_id],
                           capture_output=True, text=True, timeout=20, env=env)
        if r.returncode != 0:
            raise OSError((r.stderr or r.stdout).strip().splitlines()[-1:] or r.returncode)
        return json.loads(r.stdout)

    def _reminder(self, item: dict) -> None:
        text = item["text"] or tr("The time is up.")
        log.info("reminder: %s", text)
        while self.recorder:
            time.sleep(0.3)
        if self.cfg.sounds:
            self.sounds.play("sent")
        subprocess.Popen(["notify-send", "-a", NAME, "-u", "critical", "-i", "alarm-symbolic", tr("Reminder"), text],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.hud.show(text, tr("Reminder"), kind="stop", seconds=20, here=True)
        self._say_now(tr("A reminder: {text}", text=text) if item["text"] else text)

    def _thread_done(self, item: dict, data: dict) -> None:
        t = data["thread"]
        last = next((m["text"] for m in reversed(data.get("messages") or []) if m.get("role") == "assistant"), "")
        if t.get("pendingRequestCount"):
            head, aloud, last = tr("waits for your answer"), "The thread {title} is waiting for your answer.", ""
        elif t.get("status") == "failed":
            head, aloud = tr("ended with an error"), "The thread {title} ended with an error. {said}"
        elif t.get("status") in ("interrupted", "cancelled"):
            head, aloud = tr("was stopped"), "The thread {title} was stopped. {said}"
        else:
            head, aloud = tr("done"), "The thread {title} is done. {said}"
        title, said = item["title"], first_paragraph(last)
        log.info("thread %s: %s", item["id"], t.get("status"))
        self.hud.show(f"{title}: {head}", said, kind="ok", busy=False, seconds=12, here=True)
        threading.Thread(target=self._thread_note, args=(item, t, f"{title}: {head}", said), daemon=True).start()
        self._say_now(tr(aloud, title=title, said=said))

    def _thread_note(self, item: dict, thread: dict, title: str, text: str) -> None:
        if self._notify(title, text, {"open": tr("Open the thread")}, 30) == "open" and thread.get("link"):
            self.open_path(thread["link"])

    # ---- stopping --------------------------------------------------------------------------------

    def stop_all(self) -> bool:
        """The user said stop: speech, typing, clicking, questions and the assistant's turn. False = nothing was going on."""
        self._stops += 1
        busy = bool(self.speaker.speaking or self.desk.confirm_pending or self.turns.running())
        self.speaker.stop()
        self.typer.cancel()
        self.hands.stop()
        self.desk.refuse()
        halted = self.turns.halt()
        log.info("stop: %d turn(s) halted", halted)
        self.hud.show(tr("Stopped") if busy else tr("I am not doing anything now"), kind="stop", busy=False, seconds=2)
        if busy and self.cfg.sounds:
            self.sounds.play("cancel")
        self.bridge.changed.emit()
        return busy

    def _show_reply(self, text: str, said: str = "") -> bool:
        """The assistant's written words on the screen, silently, long enough to read. False = nothing to show."""
        text = first_paragraph(text, 200)
        if not re.search(r"\w", text):
            return False
        seconds = min(12.0, 2.5 + len(text) / 18)
        if self.cfg.hud:
            self.hud.show(text, said, kind="ok", busy=False, seconds=seconds, here=True)
        else:
            self.bridge.notify.emit(tr("Assistant"), text)
        return True

    def _say_now(self, text: str, wait: bool = False, after: bool = False) -> None:
        """``after``: finish what is being said now first."""
        if not self.cfg.tts_enabled:
            return
        text = into(text, self.cfg.voice_language)

        def run() -> None:
            self.speaker.say(text, self.cfg.tts_speed, self.bridge.changed.emit, self.cfg.tts_volume, after)
        if wait:
            run()
        else:
            threading.Thread(target=run, daemon=True, name="say").start()

    def _make_overlay(self):
        from skylark.desktop.overlay import OverlayClient

        client = OverlayClient([m.name for m in self.desk.monitors.values()])
        client.start()
        return client

    def _grab_screen(self, session: Session) -> None:
        """The screen as the user saw it when they started speaking to the assistant (background)."""
        def listening() -> None:
            if self.recorder and self.recorder.session is session and not session.texts:  # type: ignore[attr-defined]
                self.hud.show(tr("Listening…"), kind=f"listen_{session.assistant}", here=True)

        if getattr(session, "screen_thread", None):
            return
        if not self.cfg.screen_share:
            listening()
            return

        def run() -> None:
            try:
                session.screen = self.desk.screenshot("cursor")  # type: ignore[attr-defined]
            except Exception as ex:  # noqa: BLE001
                log.warning("screen for assistant: %s", ex)
            listening()

        t = threading.Thread(target=run, daemon=True, name="screen")
        session.screen_thread = t  # type: ignore[attr-defined]
        t.start()

    def transcribe_file(self, path: str, assistant: bool = False) -> dict:
        """Transcribe a WAV or raw float32 16 kHz file without typing it (for tests)."""
        try:
            audio = load_audio(path)
            clip = IO_DIR / f"file-{os.getpid()}-{time.monotonic_ns()}.f32"
            audio.tofile(clip)
            self.backend.prepare()
            t = time.monotonic()
            try:
                reply = self.backend.transcribe(str(clip), assistant=assistant)
            finally:
                clip.unlink(missing_ok=True)
            reply["wait_ms"] = round((time.monotonic() - t) * 1000)
            self.bridge.changed.emit()
            return reply
        except Exception as ex:  # noqa: BLE001
            return {"error": f"{type(ex).__name__}: {ex}"}

    def on_command(self, msg: dict) -> None:
        cmd, t = msg.get("cmd"), float(msg.get("t") or time.time())
        log.debug("command %s", msg)
        if cmd == "press":
            self.press(t)
        elif cmd == "release":
            self.release(t)
        elif cmd == "toggle":
            self.toggle()
        elif cmd == "cancel":
            self.cancel()
        elif cmd == "ask":
            text = str(msg.get("text", "")).strip()
            if text:
                self.session_n += 1
                ses = Session(self.session_n, texts=[text],
                              assistant="continue" if msg.get("continue") else "new")
                threading.Thread(target=self._command, args=(ses,), daemon=True, name="assistant").start()
        elif cmd == "stop":
            threading.Thread(target=self.stop_all, daemon=True, name="stop").start()
        elif cmd == "load":
            threading.Thread(target=self.backend.load_now, args=(msg.get("where", "gpu"),), daemon=True).start()
        elif cmd == "unload":
            self.backend.unload_all(tr("unloaded by hand"))
        elif cmd == "pause":
            self.set_paused(not self.paused)
        elif cmd == "reload":
            self.reload_config()
        elif cmd == "voice_sample":
            self.voice_sample()
        elif cmd == "sound_sample":
            self.sounds.play("start")
        elif cmd == "record_keys":
            self.shortcuts.block(bool(msg.get("on")))
        elif cmd == "retype":
            self.retype()
        elif cmd == "quit":
            self.quit()

    # ---- the dictation flow --------------------------------------------------------------

    def shortcut_pressed(self, action: str) -> None:
        if self.recorder:
            if not self.cfg.shortcut_hold:
                self.release(time.time())
            return
        self.press(time.time(), None if action == "dictate" else action, shortcut=True)

    def shortcut_released(self, action: str) -> None:
        if self.cfg.shortcut_hold:
            self.release(time.time())

    def _modifiers_up(self) -> None:
        """Before typing: the shortcut's own Meta or Alt, still held, would turn the letters into commands."""
        time.sleep(0.15 if keys.readable() else 0.6)  # unreadable keyboards: time to lift the whole hand
        end = time.monotonic() + 2
        while time.monotonic() < end and keys.held():
            time.sleep(0.03)

    def press(self, t: float, assistant: str | None = None, shortcut: bool = False) -> None:
        self.speaker.stop()  # barge-in: the button silences a spoken reply
        if self.recorder or self.paused:
            return
        if t < self.last_release_t:  # WHY: Solaar runs one process per event; a late press after its release
            return
        self.session_n += 1
        session = Session(self.session_n, shortcut=shortcut)
        self.recorder = Recorder(
            self.cfg.max_record_seconds, self.bridge.level.emit, self.bridge.limit.emit,
            on_phrase=lambda audio: self._phrase(session, audio),
            pause_s=self.cfg.phrase_pause_ms / 1000, source=self.cfg.microphone,
        )
        self.recorder.session = session  # type: ignore[attr-defined]
        try:
            self.recorder.start()
        except OSError as ex:
            self.recorder = None
            self.fail(tr("Cannot record: {error}", error=ex))
            return
        session.assistant = (assistant if self.cfg.assistant_enabled else None) if shortcut else self._assistant_mode()
        if session.assistant:
            self._grab_screen(session)
        if self.cfg.sounds:
            self.sounds.play({"new": "assistant", "continue": "assistant_continue"}.get(session.assistant or "", "start"))
        threading.Thread(target=self.backend.prepare, daemon=True, name="prepare").start()
        self.anim.start()
        self.refresh()

    def release(self, t: float, reason: str = "") -> None:
        self.last_release_t = max(self.last_release_t, t)
        rec, self.recorder = self.recorder, None
        if rec is None:
            return
        self.level = 0.0
        too_short = rec.duration < self.cfg.min_record_seconds
        session: Session = rec.session  # type: ignore[attr-defined]
        if not session.assistant and not session.shortcut and rec.phrases == 0:
            # WHY: a modifier pressed a moment after the button still counts
            session.assistant = self._assistant_mode()
            if session.assistant:
                self._grab_screen(session)

        def finish() -> None:
            audio = rec.stop()
            full = rec.all_audio()
            if rec.error and full.size == 0:
                self.bridge.notify.emit(f"{NAME}: {tr('microphone')}", rec.error)
                return
            if (too_short or full.size < RATE * 0.2) and rec.phrases == 0:
                if session.assistant:
                    self.hud.hide()
                if self.cfg.sounds:
                    self.sounds.play("cancel")
                return
            if self.cfg.sounds:
                self.sounds.play("stop")
            session.seconds = round(full.size / RATE, 1)
            session.clip = self._save_clip(full)
            session.released = time.monotonic()  # type: ignore[attr-defined]
            with self._plock:
                self.pending += 1
            self.jobs.put(Job(audio, audio.size / RATE, session, final=True))
            self.bridge.changed.emit()

        threading.Thread(target=finish, daemon=True, name="finish").start()
        if reason == "limit":
            self.show_message(NAME, tr("The recording was stopped after {seconds:g} s", seconds=self.cfg.max_record_seconds))
        self.refresh()

    def _phrase(self, session: Session, audio: np.ndarray) -> bool:
        """A phrase cut at a pause while recording: transcribe and type it now (recorder thread)."""
        if session.shortcut and not session.assistant and self.cfg.shortcut_hold:
            return False  # its keys are held: typing waits for the release
        if not session.assistant and not session.shortcut and not session.texts:
            session.assistant = self._assistant_mode()
            if session.assistant:
                self._grab_screen(session)
        # WHY: for the assistant too: phrases are transcribed while you speak (not typed), so at
        # release only the last one is left and the message goes out sooner.
        mode = self.cfg.stream
        if mode == "never":
            return False
        if mode == "gpu":
            st = self.backend.status()
            # WHY: a CPU pass costs ~4 s whatever the length: phrase by phrase only adds up waiting.
            if st.active == "cpu" and st.gpu != "loading":
                return False
        with self._plock:
            self.pending += 1
        self.jobs.put(Job(audio, audio.size / RATE, session, final=False))
        self.bridge.changed.emit()
        return True

    def _save_clip(self, audio: np.ndarray) -> str | None:
        """Keep the recording (16 kHz WAV) for tuning; only the last ``keep_clips``."""
        if self.cfg.keep_clips <= 0:
            return None
        import wave

        folder = paths.STATE_DIR / "clips"
        try:
            folder.mkdir(parents=True, exist_ok=True)
            name = datetime.now().strftime("%Y%m%d-%H%M%S") + ".wav"
            with wave.open(str(folder / name), "wb") as w:
                w.setnchannels(1)
                w.setsampwidth(2)
                w.setframerate(RATE)
                w.writeframes((np.clip(audio, -1, 1) * 32767).astype(np.int16).tobytes())
            for old in sorted(folder.glob("*.wav"))[: -self.cfg.keep_clips]:
                old.unlink(missing_ok=True)
            return name
        except OSError:
            return None

    # ---- voice assistant (Ctrl + button) ----------------------------------------------------

    def _notify(self, title: str, body: str, actions: dict[str, str], timeout_s: float) -> str | None:
        """A desktop notification with buttons; the chosen action's key, or None when it expires
        (it is then closed: Plasma keeps notifications with buttons otherwise)."""
        cmd = ["notify-send", "-a", NAME, "-i", ICON, "-p",
               "-t", str(int(timeout_s * 1000))]
        for key, label in actions.items():
            cmd += ["-A", f"{key}={label}"]
        try:
            proc = subprocess.Popen([*cmd, title, body], stdout=subprocess.PIPE, text=True)
        except OSError:
            return None
        assert proc.stdout
        nid = proc.stdout.readline().strip()
        try:
            out, _ = proc.communicate(timeout=timeout_s + 0.5)
            return out.strip() or None
        except subprocess.TimeoutExpired:
            proc.kill()
            if nid.isdigit():
                subprocess.run(["gdbus", "call", "--session", "--dest", "org.freedesktop.Notifications",
                                "--object-path", "/org/freedesktop/Notifications",
                                "--method", "org.freedesktop.Notifications.CloseNotification", nid],
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return None

    def _assistant_mode(self) -> str | None:
        """Which assistant mode the held modifiers ask for: Shift = continue, Ctrl = new."""
        if not self.cfg.assistant_enabled:
            return None
        mods = keys.held()
        if self.cfg.assistant_continue_key in mods:
            return "continue"
        if self.cfg.assistant_new_key in mods:
            return "new"
        return None

    def _last_thread(self, t3_cmd: list[str] | None = None, t3_env: dict[str, str] | None = None,
                     project: str | None = None) -> str | None:
        # WHY: if a `new` thread was just started with `--wait`, its threadId isn't written to
        # assistant.json until the turn completes; ask T3 for the newest thread in that case.
        if self._starting_new > 0 and t3_cmd and project:
            try:
                r = subprocess.run([*t3_cmd, "thread", "list", "--json", "--project", project],
                                   capture_output=True, text=True, timeout=10, env=t3_env)
                if r.returncode == 0:
                    items = json.loads(r.stdout)
                    if isinstance(items, list) and items and items[0].get("threadId"):
                        return items[0]["threadId"]
            except (OSError, ValueError, subprocess.TimeoutExpired):
                pass
        try:
            return json.loads(ASSISTANT_STATE.read_text()).get("thread_id")
        except (OSError, ValueError):
            return None

    def _command(self, ses: Session) -> None:
        """What was said to the assistant: a stop, a correction of what it is doing, a simple command
        done here, or a message for it."""
        text, running = ses.text, self.turns.running()
        intent = self.local.understand(text) if self.cfg.quick_commands else None
        if intent and intent["do"] == "stop":
            self.stop_all()
            return
        if ses.assistant == "continue" and running and self.turns.correct(text):
            log.info("correction for the running turn: %s", text)
            self.hud.show(tr("Passing your correction on"), text, seconds=0)
            return
        if intent:
            t0 = time.monotonic()
            done = self.local.run(intent)
            log.info("local %s -> %s (%.2f s)", intent, done.show if done else "assistant", time.monotonic() - t0)
            if done:
                self.hud.show(done.show, text, kind="ok" if done.ok else "stop", busy=False, seconds=2.5)
                if done.note:
                    self._meanwhile = [*self._meanwhile[-5:], (time.monotonic(), done.note)]
                if done.say:
                    self._say_now(done.say)
                elif not done.ok and self.cfg.sounds:
                    self.sounds.play("cancel")
                return
        self._to_assistant(ses)

    def _meanwhile_note(self) -> str:
        """What local commands did since the last message: "teraz go zamknij" must make sense."""
        done, self._meanwhile = [n for t, n in self._meanwhile if time.monotonic() - t < 600], []
        return f"\n\n[skylark: a moment ago, on spoken commands, this was already done without you: {'; '.join(done)}]" if done else ""

    def _to_assistant(self, ses: Session) -> None:
        """Ctrl/Shift + dictation: start a thread in the assistant project or send to the last one, and
        wait for the end of the turn. The assistant speaks for itself (its ``speak`` tool); what it
        only wrote is shown on the pill."""
        self.hud.show(tr("Thinking…"), ses.text)
        text = ses.text + self._meanwhile_note() + self._screen_note(ses) + self._voice_note()
        turn = self.turns.start(ses.text, text)
        shown = False
        try:
            shown = self._send_turn(ses, text, turn)
        finally:
            left = self.turns.finish(turn)
            if left:  # said too late for this turn: the next message
                threading.Thread(target=self._to_assistant, daemon=True, name="assistant", args=(
                    Session(ses.id, texts=left, assistant="continue"),)).start()
            elif not (shown or turn.halted or self.turns.running()):
                self.hud.hide()

    def _send_turn(self, ses: Session, text: str, turn) -> bool:
        """True = the pill shows how it ended (the reply, an error)."""
        t0 = time.monotonic()
        try:
            t3_cmd, t3_env = t3.command(self.cfg)
        except OSError as ex:
            self.hud.show(tr("It did not work"), str(ex), kind="stop", busy=False, seconds=6)
            self.bridge.notify.emit(f"{NAME}: {tr('assistant')}", tr("{error}. The assistant needs T3 Code.", error=ex))
            return True
        project = str(Path(self.cfg.assistant_project).expanduser())
        thread = self._last_thread(t3_cmd, t3_env, project) if ses.assistant == "continue" else None
        if ses.assistant == "continue" and not thread:
            self.bridge.notify.emit(f"{NAME}: {tr('assistant')}", tr("There is no conversation yet: starting a new one"))
        where = tr("same conversation") if thread else tr("new conversation")
        secs = self.cfg.assistant_confirm_seconds
        if secs > 0:
            choice = self._notify(tr("Assistant, {where}: in {seconds:g} s", where=where, seconds=secs), text,
                                  {"send": tr("Send now"), "cancel": tr("Cancel")}, secs)
            if choice == "cancel":
                log.info("assistant: cancelled")
                if self.cfg.sounds:
                    self.sounds.play("cancel")
                return False
        if thread:
            cmd = [*t3_cmd, "thread", "send", "--json", "--wait", thread, "-"]
        else:
            opt_args: list[str] = []
            for opt in self.cfg.assistant_options:
                if "=" in opt:
                    opt_args += ["--option", opt]
            cmd = [*t3_cmd, "thread", "start", "--json", "--wait", "--generate-title",
                   "--provider", self.cfg.assistant_provider, "--model", self.cfg.assistant_model,
                   *opt_args, project, "-"]
        log.info("assistant: %s", " ".join(cmd[len(t3_cmd):]))
        if self.cfg.sounds:
            self.sounds.play("sent")
        if not thread:
            self._starting_new += 1
        try:
            r = subprocess.run(cmd, input=text, capture_output=True, text=True, env=t3_env,
                               timeout=self.cfg.tts_max_wait_minutes * 60)
        except (OSError, subprocess.TimeoutExpired) as ex:
            self.bridge.notify.emit(f"{NAME}: {tr('assistant')}", tr("Could not send: {error}", error=ex))
            self.hud.show(tr("It did not work"), str(ex)[:120], kind="stop", busy=False, seconds=6)
            return True
        finally:
            if not thread:
                self._starting_new = max(0, self._starting_new - 1)
        try:
            sent = json.loads(r.stdout) if r.stdout.strip() else {}
        except ValueError:
            sent = {}
        new_id = sent.get("threadId")
        if not thread and new_id:
            ASSISTANT_STATE.parent.mkdir(parents=True, exist_ok=True)
            ASSISTANT_STATE.write_text(json.dumps({"thread_id": new_id, "started": time.time()}))
        if r.returncode not in (0, 2):
            err = (r.stderr or r.stdout).strip().splitlines()
            log.error("assistant: t3 failed: %s", r.stderr or r.stdout)
            self.bridge.notify.emit(f"{NAME}: {tr('assistant')}", tr("Could not send: {error}", error=err[-1] if err else r.returncode))
            self.hud.show(tr("It did not work"), err[-1] if err else "", kind="stop", busy=False, seconds=6)
            if self.cfg.sounds:
                self.sounds.play("error")
            return True
        dt = time.monotonic() - t0
        reply = sent.get("reply") or ""
        log.info("assistant: turn done in %.2f s (%d chars, %s)", dt, len(reply), "spoken" if turn.spoke else "silent")
        if turn.halted or turn.corrections or self.recorder:
            return False
        if turn.spoke:
            return self.hud.shown == turn.spoke
        if self.cfg.speak_replies == "always" or wants_answer(turn.said):  # it wrote the answer and did not say it
            self._say_now(first_paragraph(reply))
        return self._show_reply(reply, ses.text)

    def _screen_note(self, ses: Session) -> str:
        t = getattr(ses, "screen_thread", None)
        if t is not None:
            t.join(4)
        shot = getattr(ses, "screen", None)
        if not shot or not shot.get("shots"):
            return ""
        s = shot["shots"][0]
        cur = shot.get("cursor")
        where = f"; pointer: x={cur['x']}, y={cur['y']}" if cur and cur.get("monitor") == s["monitor"] else ""
        return (f"\n\n[skylark: the user's screen at the moment of the command, monitor {s['monitor']}: "
                f"{s['path']} ({s['width']}x{s['height']}{where}). Look at it (Read) only if the command is about "
                "what is on it.]")

    def _voice_note(self) -> str:
        """The assistant answers in the user's language; the voice may have been set to another one."""
        voice = self.cfg.voice_language
        if not self.cfg.tts_enabled or voice == self.cfg.user_language:
            return ""
        return f"\n\n[skylark: the voice reads only this language: {voice}. Word what you pass to `speak` in it.]"

    # Called from the assistant's threads: nothing here may touch Qt.
    def set_tts_speed(self, speed: float) -> None:
        config.write("tts_speed", speed)
        self.cfg.tts_speed = speed

    def set_tts_volume(self, volume: float) -> None:
        config.write("tts_volume", volume)
        self.cfg.tts_volume = volume
        self.voice_sample()

    def voice_sample(self) -> None:
        if not self.speaker.speaking:
            threading.Thread(target=self.speaker.say, daemon=True, name="sample", args=(
                tr_in(self.cfg.voice_language, "This is how I will speak now."), self.cfg.tts_speed, self.bridge.changed.emit, self.cfg.tts_volume)).start()

    def toggle(self) -> None:
        if self.recorder:
            self.release(time.time())
        else:
            self.press(time.time())

    def cancel(self) -> None:
        rec, self.recorder = self.recorder, None
        if rec:
            threading.Thread(target=rec.stop, daemon=True).start()
            if self.cfg.sounds:
                self.sounds.play("cancel")
        self.typer.cancel()
        self.refresh()

    def _process(self) -> None:
        n = 0
        while True:
            job = self.jobs.get()
            n += 1
            ses = job.session
            path = IO_DIR / f"clip-{os.getpid()}-{n}.f32"
            try:
                IO_DIR.mkdir(parents=True, exist_ok=True)
                job.audio.astype(np.float32).tofile(path)
                self.stage = "transcribing"
                self.bridge.changed.emit()
                if job.audio.size >= RATE * 0.25:
                    reply = self.backend.transcribe(str(path), context=ses.text, assistant=bool(ses.assistant))
                    text = reply.get("text", "")
                    ses.backends.add(reply.get("backend") or "?")
                    ses.models.add(reply.get("model") or "?")
                    ses.ms += int(reply.get("ms") or 0)
                    if reply.get("dropped"):
                        ses.dropped.append(reply["dropped"])
                    if text and not ses.assistant and (ses.answered or self.desk.answer(text)):
                        log.info("dictation answered a confirmation: %s", text)
                        ses.answered = True  # the rest of this recording belongs to the answer too
                        ses.texts.append(text)
                    elif text and ses.assistant:
                        ses.texts.append(text)
                        if not job.final:
                            self.hud.show(ses.text, kind=f"listen_{ses.assistant}", live=True)
                    elif text:
                        self.stage = "typing"
                        self.bridge.changed.emit()
                        if ses.shortcut:
                            self._modifiers_up()
                        self.typer.type(text + (" " if self.cfg.trailing_space else ""), self.cfg.type_delay_ms)
                        ses.texts.append(text)
            except WorkerError as ex:
                ses.errors.append(str(ex))
            except Exception as ex:  # noqa: BLE001 - the daemon must survive any one clip
                log.exception("job failed")
                ses.errors.append(f"{type(ex).__name__}: {ex}")
            finally:
                path.unlink(missing_ok=True)
                self.stage = ""
                with self._plock:
                    self.pending -= 1
            if job.final:
                released = getattr(ses, "released", None)
                ses.first_text_after = round(time.monotonic() - released, 2) if released else None
                # WHY here, with the whole text: "tak, ale najpierw…" must not count as a yes. Shift talks
                # to the thread that asks, so whatever is said answers it; Ctrl only with a clear yes or no.
                if ses.assistant and not ses.errors and self.desk.answer(ses.text, free=ses.assistant == "continue"):
                    log.info("assistant command answered a confirmation: %s", ses.text)
                    self.hud.show(ses.text, kind="ok", busy=False, seconds=2)
                elif ses.assistant and not ses.text:
                    self.hud.show(tr("I did not hear anything"), kind="stop", busy=False, seconds=2)
                elif ses.assistant and ses.text and not ses.errors:
                    log.info("assistant: text ready %.2f s after release", ses.first_text_after or 0)
                    threading.Thread(target=self._command, args=(ses,), daemon=True, name="assistant").start()
                self.bridge.done.emit({"session": ses})
            else:
                self.bridge.changed.emit()

    def on_done(self, result: dict) -> None:
        ses: Session = result["session"]
        self.last = {
            "text": ses.text,
            "backend": "+".join(sorted(ses.backends)) or None,
            "model": "+".join(sorted(ses.models)) or None,
            "seconds": ses.seconds,
            "phrases": len(ses.texts),
            "ms": ses.ms,
            "wait_ms": round((ses.first_text_after or 0) * 1000),
            "dropped": "; ".join(ses.dropped) or None,
            "error": "; ".join(ses.errors) or None,
            "clip": ses.clip,
            "assistant": ses.assistant or None,
        }
        log.info("result %s", self.last)
        if ses.errors and not ses.text:
            self.fail(ses.errors[-1])
        elif ses.text:
            entry = {"t": datetime.fromtimestamp(ses.started).isoformat(timespec="seconds"), **self.last}
            self.history.append(entry)
            self.history = self.history[-HISTORY_KEEP:]
            try:
                paths.STATE_DIR.mkdir(parents=True, exist_ok=True)
                with paths.HISTORY_FILE.open("w", encoding="utf-8") as fh:
                    for h in self.history:
                        fh.write(json.dumps(h, ensure_ascii=False) + "\n")
            except OSError:
                pass
        elif self.cfg.sounds:
            self.sounds.play("cancel")
        self.refresh()

    def fail(self, message: str) -> None:
        log.error("%s", message)
        self.error_until = time.monotonic() + 6
        if self.cfg.sounds:
            self.sounds.play("error")
        self.show_message(f"{NAME}: {tr('error')}", message)
        self.anim.start()
        self.refresh()

    # ---- tray ----------------------------------------------------------------------------

    def _fg(self):
        return QGuiApplication.palette().color(QPalette.ColorRole.WindowText)

    def _on_level(self, level: float) -> None:
        self.level = level

    def tick(self) -> None:
        self.phase = (self.phase + 0.05) % 1.0
        self._set_icon()
        st = self.backend.status()
        animating = (self.recorder or self.stage or self.pending or "loading" in (st.gpu, st.cpu)
                     or time.monotonic() < self.error_until)
        if not animating:
            self.anim.stop()
            self._set_icon()

    def _set_icon(self) -> None:
        st = self.backend.status()
        if self.recorder:
            ses = getattr(self.recorder, "session", None)
            color = {"new": icons.TEAL, "continue": icons.SKY}.get(ses.assistant if ses else None, icons.RED)
            icon = icons.recording(self.level, self.phase, color)
        elif self.stage or self.pending:
            icon = icons.working(self.phase)
        elif time.monotonic() < self.error_until:
            icon = icons.error(self._fg())
        elif self.paused:
            icon = icons.paused()
        else:
            loading = "loading" in (st.gpu, st.cpu) and st.active is None
            icon = icons.idle(self._fg(), st.active, loading, self.phase)
        self.tray.setIcon(icon)

    def refresh(self) -> None:
        st = self.backend.status()
        if "loading" in (st.gpu, st.cpu) or self.recorder or self.stage or self.pending:
            if not self.anim.isActive():
                self.anim.start()
        self._set_icon()
        self.tray.setToolTip(self.tooltip())

    def headline(self) -> str:
        st = self.backend.status()
        if self.recorder:
            ses = getattr(self.recorder, "session", None)
            if ses and ses.assistant == "new":
                return tr("🟢 Command for the assistant (new conversation)… {seconds:.0f} s", seconds=self.recorder.duration)
            if ses and ses.assistant == "continue":
                return tr("🔵 Continuing with the assistant… {seconds:.0f} s", seconds=self.recorder.duration)
            return tr("🔴 Recording… {seconds:.0f} s", seconds=self.recorder.duration)
        if self.stage == "transcribing":
            return tr("⏳ Recognizing speech…")
        if self.stage == "typing":
            return tr("⌨️ Typing…")
        if self.speaker.speaking:
            return tr("🔊 The assistant is speaking… (the button stops it)")
        if self.paused:
            return tr("⏸ Paused")
        if st.active:
            mins = tr(", unloads in {minutes:.0f} min", minutes=st.unload_in / 60) if st.unload_in is not None else ""
            return f"{'🟢' if st.active == 'gpu' else '🔵'} {tr('Ready')} · {st.active.upper()} ({st.model}){mins}"
        if "loading" in (st.gpu, st.cpu):
            where = "GPU" if st.gpu == "loading" else "CPU"
            return tr("🟡 Loading the model on the {where}…", where=where)
        return tr("⚪ Asleep · the model loads with the first dictation")

    def tooltip(self) -> str:
        st = self.backend.status()
        lines = [NAME, self.headline()]
        if st.note and not self.recorder:
            lines.append(into(st.note, current()))
        if self.last:
            if self.last.get("text"):
                text = self.last["text"]
                lines.append(tr("Last ({where} {model}, {seconds:.1f} s after you let go): {text}",
                                where=(self.last.get("backend") or "?").upper(), model=self.last.get("model") or "",
                                seconds=self.last.get("wait_ms", 0) / 1000, text=text[:80] + ("…" if len(text) > 80 else "")))
            elif not self.last.get("error"):
                lines.append(tr("Last: I did not hear anything"))
        lines.append(tr("Click: start / stop · middle button: pause"))
        return "\n".join(lines)

    def status_dict(self) -> dict:
        st = self.backend.status()
        return {
            "headline": self.headline(),
            "recording": bool(self.recorder),
            "stage": self.stage,
            "pending": self.pending,
            "paused": self.paused,
            "gpu": st.gpu,
            "cpu": st.cpu,
            "active": st.active,
            "model": st.model,
            "unload_in_s": None if st.unload_in is None else round(st.unload_in),
            "note": into(st.note, current()),
            "last": self.last,
            "level": round(self.level, 3) if self.recorder else 0,
            "kind": (self.recorder.session.assistant or "dictate") if self.recorder else "",  # type: ignore[attr-defined]
            "speaking": self.speaker.speaking,
            "assistant_working": bool(self.turns.running()),
            "shortcut_errors": self.shortcuts.errors,
            "assistant": {"said": t.said, "step": self.hud.shown} if (t := self.turns.running()) else None,
        }

    def on_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason == QSystemTrayIcon.ActivationReason.Trigger:
            self.toggle()
        elif reason == QSystemTrayIcon.ActivationReason.MiddleClick:
            self.set_paused(not self.paused)

    def build_menu(self) -> None:
        m = self.menu
        m.clear()
        head = m.addAction(self.headline())
        head.setEnabled(False)
        st = self.backend.status()
        if st.note:
            note = m.addAction(into(st.note, current()))
            note.setEnabled(False)
        m.addSeparator()

        if self.recorder:
            m.addAction(tr("Finish recording"), self.toggle)
            m.addAction(tr("Cancel recording"), self.cancel)
        else:
            m.addAction(tr("Start dictating"), self.toggle)
        if self.stage == "typing":
            m.addAction(tr("Stop typing"), self.typer.cancel)
        turn = self.turns.running()
        if turn:
            m.addAction(tr("Stop the assistant: {text}", text=turn.said[:40]), lambda: threading.Thread(target=self.stop_all, daemon=True).start())

        recent = m.addMenu(tr("Recent dictations"))
        if not self.history:
            a = recent.addAction(tr("(empty)"))
            a.setEnabled(False)
        for h in reversed(self.history[-HISTORY_MENU:]):
            text = h.get("text", "")
            label = text if len(text) <= 70 else text[:67] + "…"
            a = recent.addAction(f"{h.get('t', '')[11:16]}  {label}")
            a.setToolTip(text)
            a.triggered.connect(lambda _=False, s=text: self.copy(s))
        if self.history:
            recent.addSeparator()
            recent.addAction(tr("A click copies to the clipboard")).setEnabled(False)
        if self.history:
            m.addAction(tr("Type the last one again"), self.retype)
        m.addSeparator()

        if self.speaker.speaking:
            m.addAction(tr("Stop speaking"), self.speaker.stop)
        elif self.speaker.last_text:
            m.addAction(tr("Repeat the last reply"), lambda: self._say_now(self.speaker.last_text))
        if st.gpu != "off" or st.cpu != "off":
            m.addAction(tr("Free the memory (model)"), lambda: self.backend.unload_all(tr("unloaded by hand")))
        for label, on, change in ((tr("The assistant speaks"), self.cfg.tts_enabled, lambda v: self.change("tts_enabled", v)),
                                  (tr("The assistant sees the screen"), self.cfg.screen_share, lambda v: self.change("screen_share", v)),
                                  (tr("Pause"), self.paused, self.set_paused)):
            a = QAction(label, m, checkable=True, checked=on)
            a.triggered.connect(change)
            m.addAction(a)
        m.addSeparator()
        m.addAction(QIcon.fromTheme("configure"), tr("Settings…"), self.open_settings)
        m.addAction(QIcon.fromTheme("application-exit"), tr("Quit"), self.quit)

    # ---- menu actions --------------------------------------------------------------------

    def copy(self, text: str) -> None:
        if shutil.which("wl-copy"):
            subprocess.Popen(["wl-copy", "--", text], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        else:
            QGuiApplication.clipboard().setText(text)

    def retype(self) -> None:
        if not self.history:
            return
        text = self.history[-1]["text"] + (" " if self.cfg.trailing_space else "")
        # WHY: let the menu close and focus return to the window first.
        QTimer.singleShot(400, lambda: threading.Thread(
            target=self.typer.type, args=(text, self.cfg.type_delay_ms), daemon=True).start())

    def set_paused(self, paused: bool) -> None:
        self.paused = paused
        if paused:
            self.cancel()
        self.refresh()

    def change(self, key: str, value) -> None:
        """Change one setting: in config.toml and here (Qt thread)."""
        try:
            config.write(key, value)
        except (OSError, ValueError) as ex:
            self.show_message(f"{NAME}: {tr('settings')}", tr("Could not save {name}: {error}", name=key, error=ex))
            return
        self.reload_config()

    def _apply_shortcuts(self) -> None:
        self.shortcuts.apply({"dictate": self.cfg.shortcut_dictate, "new": self.cfg.shortcut_new,
                              "continue": self.cfg.shortcut_continue})

    def reload_config(self) -> None:
        """Take over config.toml as it is now; only what changed is set up again."""
        cfg, err = config.load()
        if err:
            self.show_message(f"{NAME}: {tr('settings')}", err)
            if not isinstance(err, config.Unknown):  # unreadable: keep what works
                return
        old = self.cfg.in_effect()
        self.cfg.__dict__.update(cfg.__dict__)
        changed = {k for k, v in self.cfg.in_effect().items() if old.get(k) != v}
        log.info("settings changed: %s", ", ".join(sorted(changed)) or "none")
        if "sound_volume" in changed:
            self.sounds = Sounds(paths.STATE_DIR / "sounds", self.cfg.sound_volume)
        if "desk_screens" in changed:
            self.desk._read_screens()
        if changed & {"voice_path", "tts_python"}:
            self.speaker.use(Path(self.cfg.tts_python).expanduser(), self.cfg.voice_path)
        if "tts_enabled" in changed and not self.cfg.tts_enabled:
            self.speaker.stop()
        if changed & {"voice_path", "tts_python", "tts_enabled"} and self.cfg.tts_enabled:
            threading.Thread(target=self.speaker.warm, daemon=True).start()
        if "accessibility" in changed and self.cfg.accessibility:
            threading.Thread(target=self.controls.warm, daemon=True).start()
        if "ui" in changed or any(k.startswith("shortcut_") for k in changed):  # KDE shows their names
            self._apply_shortcuts()
        if "mode" in changed and self.cfg.mode in ("cpu", "gpu"):
            self.backend._unload("gpu" if self.cfg.mode == "cpu" else "cpu", tr("mode: CPU only") if self.cfg.mode == "cpu" else tr("mode: GPU only"))
        if changed & {"gpu_model", "gpu_fallback_model", "cpu_model", "spoken", "style", "hotwords", "vocabulary", "beam_size",
                      "command_style", "command_words", "models_dir", "cpu_python", "cpu_threads",
                      "gpu_runtime", "image"}:
            self.backend.unload_all(tr("the model's settings changed: it will be loaded again"))
        self.refresh()

    def open_settings(self) -> None:
        # WHY systemd-run: as this service's child the window would close with every restart of the service.
        cmd = [str(paths.REPOSITORY / "install/skylark"), "settings"]
        if shutil.which("systemd-run"):
            cmd = ["systemd-run", "--user", "--collect", "--quiet", "--", *cmd]
        subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)

    def open_path(self, path) -> None:
        subprocess.Popen(["xdg-open", str(path)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def show_message(self, title: str, text: str) -> None:
        self.tray.showMessage(title, text, QSystemTrayIcon.MessageIcon.Information, 5000)

    def _load_history(self) -> list[dict]:
        try:
            lines = paths.HISTORY_FILE.read_text(encoding="utf-8").splitlines()
        except OSError:
            return []
        out = []
        for line in lines[-HISTORY_KEEP:]:
            try:
                out.append(json.loads(line))
            except ValueError:
                pass
        return out

    def quit(self) -> None:
        log.info("quitting")
        self.tray.hide()
        self.shortcuts.close()
        self.backend.shutdown()
        self.typer.close()
        self.speaker.close()
        self.later.close()
        self.controls.close()
        self.desk.close()
        try:
            paths.SOCKET.unlink()
        except FileNotFoundError:
            pass
        self.app.quit()


def run() -> int:
    import signal
    import sys

    from logging.handlers import RotatingFileHandler

    paths.STATE_DIR.mkdir(parents=True, exist_ok=True)
    handlers: list[logging.Handler] = [
        RotatingFileHandler(paths.STATE_DIR / "skylark.log", maxBytes=1_000_000, backupCount=2),
        logging.StreamHandler(sys.stderr),
    ]
    logging.basicConfig(level=logging.INFO, handlers=handlers,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")

    # WHY: without a hook of our own PyQt aborts the whole process on any exception in a slot.
    sys.excepthook = lambda *ex: log.critical("unhandled error", exc_info=ex)
    app = QApplication(sys.argv)
    app.setApplicationName("skylark")
    app.setDesktopFileName("skylark")
    app.setQuitOnLastWindowClosed(False)
    daemon = Daemon(app)
    signal.signal(signal.SIGTERM, lambda *_: daemon.quit())
    signal.signal(signal.SIGINT, lambda *_: daemon.quit())
    # WHY: Python handles signals only when the interpreter runs: wake it up from Qt's loop.
    keepalive = QTimer()
    keepalive.timeout.connect(lambda: None)
    keepalive.start(300)
    return app.exec()
