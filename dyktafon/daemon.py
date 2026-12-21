"""The dyktafon daemon: tray icon, control socket, record -> transcribe -> type."""

from __future__ import annotations

import json
import logging
import os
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
from PyQt6.QtGui import QAction, QActionGroup, QGuiApplication, QPalette
from PyQt6.QtWidgets import QApplication, QMenu, QSystemTrayIcon

from . import config, icons, keys
from .audio import RATE, Recorder, Sounds
from .backend import IO_DIR, Backend, WorkerError
from .desk import Desk, DeskError
from .kwin import KWinError
from .tts import Speaker
from .typer import Typer

log = logging.getLogger("dyktafon")

HISTORY_KEEP = 50
ASSISTANT_STATE = config.STATE_DIR / "assistant.json"  # the last assistant thread (Shift continues it)
HISTORY_MENU = 10


# Desktop commands refused while the screen is locked.
LOCKED_OUT = {"screen", "open_url", "window", "open_app", "pointer", "keys", "act", "confirm"}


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
                 "monitors", "find_page", "windows", "window", "open_app"}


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

        self.sounds = Sounds(config.STATE_DIR / "sounds", self.cfg.sound_volume)
        self.typer = Typer()
        self.speaker = Speaker(Path(self.cfg.tts_python).expanduser(), Path(self.cfg.tts_voice).expanduser())
        if self.cfg.tts_enabled:
            threading.Thread(target=self.speaker.warm, daemon=True, name="tts-warm").start()
        self.backend = Backend(self.cfg, self.bridge.changed.emit, self.bridge.notify.emit)
        self.desk = Desk(self.cfg, say=self._say_now, overlay_factory=self._make_overlay)

        self.recorder: Recorder | None = None
        self.last_release_t = 0.0
        self.level = 0.0
        self.phase = 0.0
        self.paused = False
        self.session_n = 0
        self.pending = 0  # jobs queued or in progress
        self._plock = threading.Lock()
        self._assistant_turn_gen = 0
        self._spoke_final_gen = -1
        self._starting_new = 0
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
        self._serve()
        if cfg_err:
            self.show_message("Dyktafon: ustawienia", cfg_err)
        log.info("dyktafon ready (socket %s)", config.SOCKET)

    # ---- control socket ------------------------------------------------------------------

    def _serve(self) -> None:
        config.RUNTIME_DIR.mkdir(parents=True, exist_ok=True)
        try:
            config.SOCKET.unlink()
        except FileNotFoundError:
            pass
        srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        srv.bind(str(config.SOCKET))
        os.chmod(config.SOCKET, 0o600)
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
        try:
            if cmd in ("screen", "cursor") and not self.cfg.screen_share:
                return {"ok": False, "error": "użytkownik wyłączył podgląd ekranu (tray: „Asystent widzi ekran”)"}
            # WHY: on the lock screen keys land in the password field, and screenshots are black.
            if cmd in LOCKED_OUT and self.desk.locked():
                return {"ok": False, "error": "ekran jest zablokowany: najpierw użytkownik musi go odblokować"}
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
                    return {"ok": False, "error": "pusty tekst"}
                if msg.get("final"):
                    self._spoke_final_gen = self._assistant_turn_gen
                self._say_now(text, bool(msg.get("wait")))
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
            if cmd == "pointer":
                if self.recorder:
                    return {"ok": False, "error": "użytkownik właśnie mówi: spróbuj za chwilę"}
                res = self.desk.pointer(str(msg.get("action") or "click"), msg.get("monitor"),
                                        msg.get("x"), msg.get("y"), int(msg.get("amount") or 3))
                return self._maybe_look_after(res, msg)
            if cmd == "keys":
                if self.recorder:
                    return {"ok": False, "error": "użytkownik właśnie mówi: spróbuj za chwilę"}
                if msg.get("combo"):
                    res = self.desk.combo(str(msg["combo"]))
                else:
                    text = str(msg.get("text") or "")
                    ok = self.typer.type(text, self.cfg.type_delay_ms)
                    if not ok:
                        return {"ok": False, "error": "nie udało się wpisać"}
                    if msg.get("press_enter"):
                        self.desk.combo("enter")
                    res = {"ok": True}
                return self._maybe_look_after(res, msg)
            if cmd == "act":
                if self.recorder:
                    return {"ok": False, "error": "użytkownik właśnie mówi: spróbuj za chwilę"}
                res = self._desk_act(list(msg.get("steps") or []))
                return self._maybe_look_after(res, msg)
            if cmd == "confirm":
                return self.desk.confirm(str(msg.get("text") or "Czy mogę?"), float(msg.get("timeout") or 30))
        except (DeskError, KWinError) as ex:
            return {"ok": False, "error": str(ex)}
        except Exception as ex:  # noqa: BLE001
            log.exception("desk %s", cmd)
            return {"ok": False, "error": f"{type(ex).__name__}: {ex}"}
        return {"ok": False, "error": f"nieznane polecenie {cmd}"}

    def _maybe_look_after(self, res: dict, msg: dict) -> dict:
        look = msg.get("look_after")
        if res.get("ok") and look and self.cfg.screen_share:
            delay = min(max(float(msg.get("look_delay", 0.15)), 0.0), 5.0)
            if delay > 0:
                time.sleep(delay)
            shot = self.desk.screenshot(str(look))
            res = {**res, "shots": shot.get("shots"), "cursor": shot.get("cursor"), "note": shot.get("note")}
        return res

    def _desk_act(self, steps: list[dict]) -> dict:
        done = 0
        for step in steps:
            if self.recorder:
                return {"ok": False, "done": done, "error": "użytkownik właśnie mówi: przerwano"}
            act = str(step.get("action") or "")
            if act in ("move", "click", "double_click", "right_click", "middle_click", "scroll"):
                r = self.desk.pointer(act, step.get("monitor"), step.get("x"), step.get("y"), int(step.get("amount") or 3))
                if not r.get("ok"):
                    return {**r, "done": done}
            elif act == "type":
                ok = self.typer.type(str(step.get("text") or ""), self.cfg.type_delay_ms)
                if not ok:
                    return {"ok": False, "done": done, "error": "nie udało się wpisać"}
                if step.get("press_enter"):
                    self.desk.combo("enter")
            elif act == "keys":
                r = self.desk.combo(str(step.get("combo") or ""))
                if not r.get("ok"):
                    return {**r, "done": done}
            elif act == "open_url":
                r = self.desk.open_url(str(step.get("url") or ""))
                if not r.get("ok"):
                    return {**r, "done": done}
            elif act == "wait":
                time.sleep(min(max(float(step.get("seconds", 0.2)), 0.0), 10.0))
            else:
                return {"ok": False, "done": done, "error": f"nieznany krok: {act!r}"}
            done += 1
        return {"ok": True, "done": done}

    def _say_now(self, text: str, wait: bool = False) -> None:
        def run() -> None:
            self.speaker.say(text, self.cfg.tts_speed, self.bridge.changed.emit, self.cfg.tts_volume)
        if wait:
            run()
        else:
            threading.Thread(target=run, daemon=True, name="say").start()

    def _make_overlay(self):
        from .overlay import OverlayClient

        client = OverlayClient([m.name for m in self.desk.monitors.values()])
        client.start()
        return client

    def _grab_screen(self, session: Session) -> None:
        """The screen as the user saw it when they started speaking to the assistant (background)."""
        if not self.cfg.screen_share or getattr(session, "screen_thread", None):
            return

        def run() -> None:
            try:
                session.screen = self.desk.screenshot("cursor")  # type: ignore[attr-defined]
            except Exception as ex:  # noqa: BLE001
                log.warning("screen for assistant: %s", ex)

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
                threading.Thread(target=self._to_assistant, args=(ses,), daemon=True, name="assistant").start()
        elif cmd == "load":
            threading.Thread(target=self.backend.load_now, args=(msg.get("where", "gpu"),), daemon=True).start()
        elif cmd == "unload":
            self.backend.unload_all("zwolniony ręcznie")
        elif cmd == "pause":
            self.set_paused(not self.paused)
        elif cmd == "reload":
            self.reload_config()
        elif cmd == "quit":
            self.quit()

    # ---- the dictation flow --------------------------------------------------------------

    def press(self, t: float) -> None:
        self.speaker.stop()  # barge-in: the button silences a spoken reply
        if self.recorder or self.paused:
            return
        if t < self.last_release_t:  # WHY: Solaar runs one process per event; a late press after its release
            return
        self.session_n += 1
        session = Session(self.session_n)
        self.recorder = Recorder(
            self.cfg.max_record_seconds, self.bridge.level.emit, self.bridge.limit.emit,
            on_phrase=lambda audio: self._phrase(session, audio),
            pause_s=self.cfg.phrase_pause_ms / 1000,
        )
        self.recorder.session = session  # type: ignore[attr-defined]
        try:
            self.recorder.start()
        except OSError as ex:
            self.recorder = None
            self.fail(f"Nie mogę nagrywać: {ex}")
            return
        session.assistant = self._assistant_mode()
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
        if not session.assistant and rec.phrases == 0:
            # WHY: a modifier pressed a moment after the button still counts
            session.assistant = self._assistant_mode()
            if session.assistant:
                self._grab_screen(session)

        def finish() -> None:
            audio = rec.stop()
            full = rec.all_audio()
            if rec.error and full.size == 0:
                self.bridge.notify.emit("Dyktafon: mikrofon", rec.error)
                return
            if (too_short or full.size < RATE * 0.2) and rec.phrases == 0:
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
            self.show_message("Dyktafon", f"Nagranie przerwane po {self.cfg.max_record_seconds:g} s")
        self.refresh()

    def _phrase(self, session: Session, audio: np.ndarray) -> bool:
        """A phrase cut at a pause while recording: transcribe and type it now (recorder thread)."""
        if not session.assistant and not session.texts:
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

        folder = config.STATE_DIR / "clips"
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
        cmd = ["notify-send", "-a", "Dyktafon", "-i", "audio-input-microphone", "-p",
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

    def _t3(self) -> tuple[list[str], dict[str, str]]:
        """The t3 CLI command. WHY: ~/.local/bin/t3 mounts the AppImage on every call (~0.35 s);
        while the desktop app runs, its mount already has the CLI: run that directly."""
        app = Path(self.cfg.t3_appimage).expanduser()
        env = dict(os.environ)
        cache_dir = config.RUNTIME_DIR / "node-cache"
        cache_dir.mkdir(parents=True, exist_ok=True)
        for mount in sorted(Path("/tmp").glob(".mount_T3-Cod*")):
            exe, entry = mount / "t3code", mount / "resources/app.asar/apps/server/dist/bin.mjs"
            if exe.exists():
                env |= {"ELECTRON_RUN_AS_NODE": "1", "APPIMAGE": str(app),
                        "NODE_COMPILE_CACHE": str(cache_dir),
                        "T3CODE_HOME": env.get("T3CODE_HOME", str(Path.home() / ".t3")),
                        "T3CODE_CLI_PATH": str(Path.home() / ".t3/bin/t3")}
                return [str(exe), str(entry)], env
        return [str(Path(self.cfg.t3_cli).expanduser())], env

    def _last_thread(self, t3: list[str] | None = None, t3_env: dict[str, str] | None = None,
                     project: str | None = None) -> str | None:
        # WHY: if a `new` thread was just started with `--wait`, its threadId isn't written to
        # assistant.json until the turn completes; ask T3 for the newest thread in that case.
        if self._starting_new > 0 and t3 and project:
            try:
                r = subprocess.run([*t3, "thread", "list", "--json", "--project", project],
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

    def _to_assistant(self, ses: Session) -> None:
        """Ctrl/Shift + dictation: start a thread in the assistant project or send to the last one.

        When TTS is enabled, uses T3's built-in ``--wait`` so the reply arrives the millisecond
        the turn finishes (zero 1.5 s polling delay, single CLI spawn).
        """
        text = ses.text + self._screen_note(ses)
        t0 = time.monotonic()
        t3, t3_env = self._t3()
        project = str(Path(self.cfg.assistant_project).expanduser())
        thread = self._last_thread(t3, t3_env, project) if ses.assistant == "continue" else None
        if ses.assistant == "continue" and not thread:
            self.bridge.notify.emit("Dyktafon: asystent", "Nie ma jeszcze wątku asystenta: zaczynam nowy")
        where = "do tego samego wątku" if thread else "nowy wątek"
        secs = self.cfg.assistant_confirm_seconds
        if secs > 0:
            choice = self._notify(f"Asystent, {where}: za {secs:g} s", text,
                                  {"send": "Wyślij teraz", "cancel": "Anuluj"}, secs)
            if choice == "cancel":
                log.info("assistant: cancelled")
                if self.cfg.sounds:
                    self.sounds.play("cancel")
                return
        wait = self.cfg.tts_enabled
        if thread:
            cmd = [*t3, "thread", "send", "--json", *(["--wait"] if wait else []), thread, "-"]
        else:
            opt_args: list[str] = []
            for opt in self.cfg.assistant_options:
                if "=" in opt:
                    opt_args += ["--option", opt]
            cmd = [*t3, "thread", "start", "--json", *(["--wait"] if wait else []), "--generate-title",
                   "--provider", self.cfg.assistant_provider, "--model", self.cfg.assistant_model,
                   *opt_args, project, "-"]
        log.info("assistant: %s", " ".join(cmd[len(t3):]))
        self._assistant_turn_gen += 1
        my_gen = self._assistant_turn_gen
        if wait:
            if self.cfg.sounds:
                self.sounds.play("sent")
            title = "Wysłane do asystenta" + (" (ten sam wątek)" if thread else "")
            def _show_sent_notif() -> None:
                if self._notify(title, text, {"open": "Otwórz T3"}, 6) == "open":
                    subprocess.Popen([*t3, "app", project], env=t3_env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            threading.Thread(target=_show_sent_notif, daemon=True, name="sent-notif").start()
        if not thread:
            self._starting_new += 1
        try:
            timeout = self.cfg.tts_max_wait_minutes * 60 if wait else 90
            r = subprocess.run(cmd, input=text, capture_output=True, text=True, timeout=timeout, env=t3_env)
        except (OSError, subprocess.TimeoutExpired) as ex:
            self.bridge.notify.emit("Dyktafon: asystent", f"Nie udało się wysłać: {ex}")
            return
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
            self.bridge.notify.emit("Dyktafon: asystent", "Nie udało się wysłać: " + (err[-1] if err else f"kod {r.returncode}"))
            if self.cfg.sounds:
                self.sounds.play("error")
            return
        dt = time.monotonic() - t0
        if wait:
            reply_text = sent.get("reply") or ""
            log.info("assistant: turn done in %.2f s (%d chars)", dt, len(reply_text))
            if reply_text and self.cfg.tts_enabled and not self.recorder and self._spoke_final_gen != my_gen:
                self.speaker.say(reply_text, self.cfg.tts_speed, self.bridge.changed.emit, self.cfg.tts_volume)
        else:
            log.info("assistant: sent in %.2f s: %s", dt, r.stdout.strip()[:160])
            if self.cfg.sounds:
                self.sounds.play("sent")
            title = "Wysłane do asystenta" + (" (ten sam wątek)" if thread else "")
            if self._notify(title, text, {"open": "Otwórz T3"}, 8) == "open":
                subprocess.Popen([*t3, "app", project], env=t3_env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def _screen_note(self, ses: Session) -> str:
        t = getattr(ses, "screen_thread", None)
        if t is not None:
            t.join(4)
        shot = getattr(ses, "screen", None)
        if not shot or not shot.get("shots"):
            return ""
        s = shot["shots"][0]
        cur = shot.get("cursor")
        where = f"; kursor: x={cur['x']}, y={cur['y']}" if cur and cur.get("monitor") == s["monitor"] else ""
        side = {"left": "lewy", "right": "prawy", "middle": "środkowy", "top": "górny", "bottom": "dolny",
                "main": "jedyny"}.get(s["monitor"], s["monitor"])
        return (f"\n\n[dyktafon: ekran użytkownika w chwili polecenia, monitor {s['monitor']} ({side}): "
                f"{s['path']} ({s['width']}x{s['height']}{where}). Obejrzyj go (Read) tylko jeśli "
                f"polecenie dotyczy tego, co widać.]")

    def set_tts_speed(self, speed: float) -> None:
        self._write_setting("tts_speed", f"{speed:g}")
        self.cfg.tts_speed = speed

    def set_tts_volume(self, volume: float) -> None:
        self._write_setting("tts_volume", f"{volume:g}")
        self.cfg.tts_volume = volume
        if not self.speaker.speaking:  # a short sample at the new level
            threading.Thread(target=self.speaker.say, daemon=True, args=(
                "Tak będę teraz mówić.", self.cfg.tts_speed, self.bridge.changed.emit, volume)).start()

    def toggle_screen_share(self, on: bool) -> None:
        self._write_setting("screen_share", "true" if on else "false")
        self.cfg.screen_share = on

    def toggle_tts(self, on: bool) -> None:
        self._write_setting("tts_enabled", "true" if on else "false")
        self.cfg.tts_enabled = on
        if on:
            threading.Thread(target=self.speaker.warm, daemon=True).start()
        else:
            self.speaker.stop()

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
                    elif text:
                        self.stage = "typing"
                        self.bridge.changed.emit()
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
                elif ses.assistant and ses.text and not ses.errors:
                    log.info("assistant: text ready %.2f s after release", ses.first_text_after or 0)
                    threading.Thread(target=self._to_assistant, args=(ses,), daemon=True, name="assistant").start()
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
                config.STATE_DIR.mkdir(parents=True, exist_ok=True)
                with config.HISTORY_FILE.open("w", encoding="utf-8") as fh:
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
        self.show_message("Dyktafon: błąd", message)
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
                return f"🟢 Polecenie dla asystenta (nowy wątek)… {self.recorder.duration:.0f} s"
            if ses and ses.assistant == "continue":
                return f"🔵 Ciąg dalszy dla asystenta… {self.recorder.duration:.0f} s"
            return f"🔴 Nagrywam… {self.recorder.duration:.0f} s"
        if self.stage == "transcribing":
            return "⏳ Rozpoznaję mowę…"
        if self.stage == "typing":
            return "⌨️ Wpisuję…"
        if self.speaker.speaking:
            return "🔊 Czytam odpowiedź asystenta… (przycisk przerywa)"
        if self.paused:
            return "⏸ Wstrzymany"
        if st.active:
            mins = f", zwolnię za {st.unload_in / 60:.0f} min" if st.unload_in is not None else ""
            return f"{'🟢' if st.active == 'gpu' else '🔵'} Gotowy · {st.active.upper()} ({st.model}){mins}"
        if "loading" in (st.gpu, st.cpu):
            where = "GPU" if st.gpu == "loading" else "CPU"
            return f"🟡 Ładuję model na {where}…"
        return "⚪ Uśpiony · model załaduje się przy pierwszym dyktowaniu"

    def tooltip(self) -> str:
        st = self.backend.status()
        lines = ["Dyktafon", self.headline()]
        if st.note and not self.recorder:
            lines.append(st.note)
        if self.last:
            if self.last.get("text"):
                text = self.last["text"]
                lines.append(f"Ostatnio ({(self.last.get('backend') or '?').upper()} {self.last.get('model') or ''}, "
                             f"{self.last.get('wait_ms', 0) / 1000:.1f} s po puszczeniu): "
                             f"{text[:80]}{'…' if len(text) > 80 else ''}")
            elif not self.last.get("error"):
                lines.append("Ostatnio: nic nie usłyszałem")
        lines.append("Przytrzymaj przycisk DPI i mów · klik ikony = start/stop")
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
            "note": st.note,
            "last": self.last,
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
            note = m.addAction(st.note)
            note.setEnabled(False)
        m.addSeparator()

        if self.recorder:
            m.addAction("⏹ Zakończ nagrywanie", self.toggle)
            m.addAction("✖ Anuluj nagrywanie", self.cancel)
        else:
            m.addAction("🎙 Zacznij dyktować", self.toggle)
        if self.stage == "typing":
            m.addAction("✖ Przerwij wpisywanie", self.typer.cancel)

        recent = m.addMenu("🕘 Ostatnie dyktowania")
        if not self.history:
            a = recent.addAction("(pusto)")
            a.setEnabled(False)
        for h in reversed(self.history[-HISTORY_MENU:]):
            text = h.get("text", "")
            label = text if len(text) <= 70 else text[:67] + "…"
            a = recent.addAction(f"{h.get('t', '')[11:16]}  {label}")
            a.setToolTip(text)
            a.triggered.connect(lambda _=False, s=text: self.copy(s))
        if self.history:
            recent.addSeparator()
            recent.addAction("Kliknięcie kopiuje do schowka").setEnabled(False)
        if self.history:
            m.addAction("⌨️ Wpisz ponownie ostatnie", self.retype)
        m.addSeparator()

        model = m.addMenu("🧠 Model")
        if st.gpu == "off":
            model.addAction(f"Załaduj teraz na GPU ({self.cfg.gpu_model})",
                            lambda: self.on_command({"cmd": "load", "where": "gpu"}))
        if st.cpu == "off" and st.gpu == "off":
            model.addAction(f"Załaduj teraz na CPU ({self.cfg.cpu_model})",
                            lambda: self.on_command({"cmd": "load", "where": "cpu"}))
        if st.gpu != "off" or st.cpu != "off":
            model.addAction("Zwolnij model (VRAM / RAM)", lambda: self.backend.unload_all("zwolniony ręcznie"))
        model.addSeparator()
        group = QActionGroup(model)
        for key, label in (("auto", "Automatycznie (GPU, gdy wolne)"), ("gpu", "Zawsze GPU"), ("cpu", "Zawsze CPU")):
            a = QAction(label, model, checkable=True, checked=self.cfg.mode == key)
            a.triggered.connect(lambda _=False, k=key: self.set_mode(k))
            group.addAction(a)
            model.addAction(a)

        voice = m.addMenu(f"🔊 Odpowiedzi głosem ({self.cfg.tts_speed:g}×, {self.cfg.tts_volume:.0%})"
                          if self.cfg.tts_enabled
                          else "🔇 Odpowiedzi głosem (wyłączone)")
        on = QAction("Czytaj odpowiedzi asystenta", voice, checkable=True, checked=self.cfg.tts_enabled)
        on.triggered.connect(self.toggle_tts)
        voice.addAction(on)
        voice.addSeparator()
        speeds = QActionGroup(voice)
        for sp in (1.0, 1.25, 1.5, 1.75, 2.0, 2.25, 2.5):
            a = QAction(f"Tempo {sp:g}×", voice, checkable=True, checked=abs(self.cfg.tts_speed - sp) < 0.01)
            a.triggered.connect(lambda _=False, v=sp: self.set_tts_speed(v))
            speeds.addAction(a)
            voice.addAction(a)
        voice.addSeparator()
        vols = QActionGroup(voice)
        for vol in (0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9, 1.0):
            a = QAction(f"Głośność {vol:.0%}", voice, checkable=True, checked=abs(self.cfg.tts_volume - vol) < 0.01)
            a.triggered.connect(lambda _=False, v=vol: self.set_tts_volume(v))
            vols.addAction(a)
            voice.addAction(a)
        voice.addSeparator()
        if self.speaker.speaking:
            voice.addAction("⏹ Przestań mówić", self.speaker.stop)
        if self.speaker.last_text:
            voice.addAction("🔁 Powtórz ostatnią odpowiedź", lambda: threading.Thread(
                target=self.speaker.say,
                args=(self.speaker.last_text, self.cfg.tts_speed, self.bridge.changed.emit, self.cfg.tts_volume),
                daemon=True).start())

        eyes = QAction("👁 Asystent widzi ekran", m, checkable=True, checked=self.cfg.screen_share)
        eyes.triggered.connect(self.toggle_screen_share)
        m.addAction(eyes)

        sounds = QAction("🔔 Dźwięki", m, checkable=True, checked=self.cfg.sounds)
        sounds.triggered.connect(self.toggle_sounds)
        m.addAction(sounds)
        pause = QAction("⏸ Wstrzymaj (przycisk nic nie robi)", m, checkable=True, checked=self.paused)
        pause.triggered.connect(lambda checked: self.set_paused(checked))
        m.addAction(pause)
        m.addSeparator()
        m.addAction("⚙ Otwórz ustawienia", self.open_config)
        m.addAction("↻ Przeładuj ustawienia", self.reload_config)
        m.addAction("📄 Pokaż log", lambda: self.open_path(config.STATE_DIR / "dyktafon.log"))
        m.addSeparator()
        m.addAction("Zakończ", self.quit)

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

    def set_mode(self, mode: str) -> None:
        self._write_setting("mode", f'"{mode}"')
        self.cfg.mode = mode
        if mode == "cpu":
            self.backend._unload("gpu", "tryb: tylko CPU")
        elif mode == "gpu":
            self.backend._unload("cpu", "tryb: tylko GPU")
        self.refresh()

    def toggle_sounds(self, on: bool) -> None:
        self._write_setting("sounds", "true" if on else "false")
        self.cfg.sounds = on

    def _write_setting(self, key: str, value: str) -> None:
        """Change one ``key = value`` line of config.toml, keeping its comments."""
        try:
            lines = config.CONFIG_FILE.read_text(encoding="utf-8").splitlines()
        except OSError:
            return
        # Tables ([places]) come last in TOML: settings stay above the first one.
        end = next((i for i, line in enumerate(lines) if line.lstrip().startswith("[")), len(lines))
        for i, line in enumerate(lines[:end]):
            if line.split("=", 1)[0].strip() == key and not line.lstrip().startswith("#"):
                lines[i] = f"{key} = {value}"
                break
        else:
            lines.insert(end, f"{key} = {value}")
        config.CONFIG_FILE.write_text("\n".join(lines) + "\n", encoding="utf-8")

    def reload_config(self) -> None:
        cfg, err = config.load()
        if err:
            self.show_message("Dyktafon: ustawienia", err)
        keys_ = ("gpu_model", "cpu_model", "language", "prompt", "hotwords", "vocabulary", "beam_size",
                 "assistant_prompt", "assistant_vocabulary", "places")
        model_changed = any(getattr(cfg, k) != getattr(self.cfg, k) for k in keys_)
        self.cfg.__dict__.update(cfg.__dict__)
        self.sounds = Sounds(config.STATE_DIR / "sounds", self.cfg.sound_volume)
        self.desk._read_screens()
        if model_changed:
            self.backend.unload_all("ustawienia modelu zmienione: załaduję go od nowa")
        self.show_message("Dyktafon", "Ustawienia przeładowane")
        self.refresh()

    def open_config(self) -> None:
        self.open_path(config.CONFIG_FILE)

    def open_path(self, path) -> None:
        subprocess.Popen(["xdg-open", str(path)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def show_message(self, title: str, text: str) -> None:
        self.tray.showMessage(title, text, QSystemTrayIcon.MessageIcon.Information, 5000)

    def _load_history(self) -> list[dict]:
        try:
            lines = config.HISTORY_FILE.read_text(encoding="utf-8").splitlines()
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
        self.backend.shutdown()
        self.typer.close()
        self.speaker.close()
        self.desk.close()
        try:
            config.SOCKET.unlink()
        except FileNotFoundError:
            pass
        self.app.quit()


def run() -> int:
    import signal
    import sys

    from logging.handlers import RotatingFileHandler

    config.STATE_DIR.mkdir(parents=True, exist_ok=True)
    handlers: list[logging.Handler] = [
        RotatingFileHandler(config.STATE_DIR / "dyktafon.log", maxBytes=1_000_000, backupCount=2),
        logging.StreamHandler(sys.stderr),
    ]
    logging.basicConfig(level=logging.INFO, handlers=handlers,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")

    app = QApplication(sys.argv)
    app.setApplicationName("dyktafon")
    app.setDesktopFileName("dyktafon")
    app.setQuitOnLastWindowClosed(False)
    daemon = Daemon(app)
    signal.signal(signal.SIGTERM, lambda *_: daemon.quit())
    signal.signal(signal.SIGINT, lambda *_: daemon.quit())
    # WHY: Python handles signals only when the interpreter runs: wake it up from Qt's loop.
    keepalive = QTimer()
    keepalive.timeout.connect(lambda: None)
    keepalive.start(300)
    return app.exec()
