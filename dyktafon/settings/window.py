"""What the settings window knows and does; qml/ draws it."""

from __future__ import annotations

import json
import logging
import subprocess
import sys
import threading
import time
from dataclasses import asdict, fields
from pathlib import Path

from PyQt6.QtCore import QObject, Qt, QTimer, QUrl, pyqtProperty, pyqtSignal, pyqtSlot
from PyQt6.QtGui import QFontDatabase, QGuiApplication, QIcon, QKeySequence
from PyQt6.QtQml import QJSValue, QQmlApplicationEngine
from PyQt6.QtQuickControls2 import QQuickStyle

from .. import brand, browser, config, doctor, fetch, gpu, icons, t3
from ..__main__ import send

log = logging.getLogger("dyktafon.settings")

QML = Path(__file__).with_name("qml")
LANGUAGES = [("pl", "Polski"), ("en", "Angielski"), ("de", "Niemiecki"), ("uk", "Ukraiński"), ("cs", "Czeski"), ("es", "Hiszpański"),
             ("fr", "Francuski"), ("it", "Włoski"), ("auto", "Wykrywaj sam")]
# The sky before sunrise: night blue, haze, the warm line on the horizon.
LIGHT = {"bg": "#F3F5FA", "panel": "#FFFFFF", "line": "#E2E6F0", "field": "#F3F5FA", "ink": "#151B34", "soft": "#5C6582",
         "accent": "#D9634F", "accentInk": "#FFFFFF", "main": "#26326B", "mainInk": "#FFFFFF", "hover": "#E9EDF6",
         "good": "#1C8A62", "warn": "#A86400", "bad": "#C23B3B"}
DARK = {"bg": "#10142A", "panel": "#181D38", "line": "#2A3155", "field": "#10142A", "ink": "#EEF0FA", "soft": "#9DA6C8",
        "accent": "#F0866F", "accentInk": "#23100B", "main": "#FFC08A", "mainInk": "#2A1608", "hover": "#222849",
        "good": "#4CD3A0", "warn": "#FFB84D", "bad": "#FF8080"}


def _plain(value):
    return value.toVariant() if isinstance(value, QJSValue) else value


class Window(QObject):
    valuesChanged = pyqtSignal()
    statusChanged = pyqtSignal()
    themeChanged = pyqtSignal()
    listsChanged = pyqtSignal()
    checksChanged = pyqtSignal()
    busyChanged = pyqtSignal()
    said = pyqtSignal(str, bool)  # a line at the bottom; True = something went wrong
    _later = pyqtSignal(object)  # run this in the window's thread

    def __init__(self, page: str) -> None:
        super().__init__()
        self._page = page
        self.cfg, err = config.load()
        self._status: dict = {}
        self._checks: list[dict] = []
        self._checking = False
        self._recording = False
        self._busy: dict[str, str] = {}
        self._providers = t3.providers()
        self._later.connect(lambda job: job())
        QGuiApplication.styleHints().colorSchemeChanged.connect(lambda _s: self.themeChanged.emit())
        # One reload for a burst of changes (a slider, a typed list).
        self._reload = QTimer(singleShot=True, interval=250)
        self._reload.timeout.connect(self._tell_daemon)
        self._after_reload = ""
        self._poll = QTimer(interval=1000)
        self._poll.timeout.connect(self.poll)
        self._poll.start()
        self._polling = False
        self._mtime = self._stamp()
        if err:
            QTimer.singleShot(400, lambda: self.said.emit(err, True))
        self.poll()

    # ---- what the window shows ------------------------------------------------------------------------

    @pyqtProperty(str, constant=True)
    def name(self) -> str:
        return brand.NAME

    @pyqtProperty(str, constant=True)
    def tagline(self) -> str:
        return brand.TAGLINE

    @pyqtProperty(str, constant=True)
    def version(self) -> str:
        return brand.VERSION

    @pyqtProperty(str, constant=True)
    def startPage(self) -> str:  # noqa: N802
        return self._page

    @pyqtProperty(str, constant=True)
    def mono(self) -> str:
        return QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont).family()

    @pyqtProperty("QVariantList", constant=True)
    def dawn(self) -> list:
        return [{"at": at, "color": color} for at, color in icons.DAWN]

    @pyqtProperty("QVariantMap", notify=themeChanged)
    def theme(self) -> dict:
        return DARK if QGuiApplication.styleHints().colorScheme() == Qt.ColorScheme.Dark else LIGHT

    @pyqtProperty("QVariantMap", notify=valuesChanged)
    def values(self) -> dict:
        return {f.name: getattr(self.cfg, f.name) for f in fields(config.Config)}

    @pyqtProperty("QVariantMap", notify=statusChanged)
    def status(self) -> dict:
        return self._status

    @pyqtProperty("QVariantList", constant=True)
    def languages(self) -> list:
        return [{"id": k, "label": v} for k, v in LANGUAGES]

    @pyqtProperty("QVariantList", notify=valuesChanged)
    def providers(self) -> list:
        found = [{"id": p["id"], "label": p["label"] + ("" if p["ready"] else " (niezalogowany)")} for p in self._providers]
        if self.cfg.assistant_provider not in [p["id"] for p in found]:
            found.append({"id": self.cfg.assistant_provider, "label": f"{self.cfg.assistant_provider} (nie ma go w T3 Code)"})
        return found

    def _provider(self) -> dict:
        return next((p for p in self._providers if p["id"] == self.cfg.assistant_provider), {"models": [], "hooks": False, "label": ""})

    def _model(self) -> dict:
        return next((m for m in self._provider()["models"] if m["id"] == self.cfg.assistant_model), {"options": []})

    @pyqtProperty("QVariantList", notify=valuesChanged)
    def models(self) -> list:
        found = [{"id": m["id"], "label": m["label"]} for m in self._provider()["models"]]
        if self.cfg.assistant_model not in [m["id"] for m in found]:
            found.append({"id": self.cfg.assistant_model, "label": f"{self.cfg.assistant_model} (wpisany ręcznie)"})
        return found

    @pyqtProperty("QVariantList", notify=valuesChanged)
    def modelOptions(self) -> list:  # noqa: N802
        chosen = dict(o.split("=", 1) for o in self.cfg.assistant_options if "=" in o)
        return [{**o, "value": chosen.get(o["id"], o["default"])} for o in self._model()["options"]]

    @pyqtProperty(str, notify=valuesChanged)
    def providerNote(self) -> str:  # noqa: N802
        p = self._provider()
        if not p["label"]:
            return "Nie widzę tego dostawcy w T3 Code. Włącz go i zaloguj w T3 Code: Settings → Providers."
        if p["hooks"]:
            return ""
        return (f"{p['label']} działa bez haków Claude Code: „stop” i poprawki docierają dopiero przy następnym użyciu pulpitu, "
                "a polecenia w terminalu nie pytają o zgodę.")

    @pyqtProperty("QVariantList", notify=listsChanged)
    def voices(self) -> list:
        have = {p.stem for p in config.VOICES_DIR.glob("*.onnx")}
        names = {k: label for k, (_, label, _u) in fetch.VOICES.items()}
        lang = {k: code for k, (code, _l, _u) in fetch.VOICES.items()}
        current = self.cfg.voice_path.stem
        rows = [*fetch.VOICES, *sorted(have - set(fetch.VOICES)), *([current] if current not in have | set(fetch.VOICES) else [])]
        said = dict(LANGUAGES)
        return [{"id": n, "label": names.get(n, n), "lang": said.get(lang.get(n, n.split("_")[0]), n.split("_")[0]),
                 "installed": n in have or (n == current and self.cfg.voice_path.exists())} for n in rows]

    @pyqtProperty(str, notify=valuesChanged)
    def voice(self) -> str:
        return self.cfg.voice_path.stem

    @pyqtProperty("QVariantList", notify=listsChanged)
    def whisperModels(self) -> list:  # noqa: N802
        note = {"large-v3": "najdokładniejszy", "large-v3-turbo": "najszybszy", "large-v2": "starszy"}
        return [{"id": n, "label": n, "note": note[n], "gb": fetch.MODEL_SIZE_GB[n], "vram": config.MODEL_VRAM_GB[n],
                 "installed": self.cfg.model_path(n) is not None} for n in config.MODEL_REPOS]

    @pyqtProperty(str, constant=True)
    def gpuText(self) -> str:  # noqa: N802
        how, vram = gpu.runtime(self.cfg.gpu_runtime), gpu.vram_gb()
        if how is None:
            return "Nie widzę karty AMD z ROCm ani NVIDIA. Whisper pracuje na procesorze."
        kind = "AMD (ROCm)" if how == "podman" else "NVIDIA (CUDA)"
        return kind + (f", {vram[1]:.0f} GB pamięci" if vram else "")

    @pyqtProperty("QVariantList", constant=True)
    def monitors(self) -> list:
        return [{"id": s.name(), "label": f"{s.manufacturer()} {s.model()}".strip() or s.name(),
                 "size": f"{round(s.geometry().width() * s.devicePixelRatio())} × {round(s.geometry().height() * s.devicePixelRatio())}",
                 "x": s.geometry().x(), "y": s.geometry().y(), "w": s.geometry().width(), "h": s.geometry().height()}
                for s in QGuiApplication.screens()]

    @pyqtProperty("QVariantList", constant=True)
    def browsers(self) -> list:
        return [{"id": "auto", "label": "Domyślna systemu"},
                *({"id": b.name, "label": b.label} for b in browser.BROWSERS if b.command)]

    @pyqtProperty("QVariantList", notify=valuesChanged)
    def places(self) -> list:
        return [{"name": k, "url": v} for k, v in self.cfg.places.items()]

    @property
    def _memory_file(self) -> Path:
        return Path(self.cfg.assistant_project).expanduser() / "MEMORY.local.md"

    @pyqtProperty("QVariantList", notify=listsChanged)
    def memory(self) -> list:
        try:
            lines = self._memory_file.read_text(encoding="utf-8").splitlines()
        except OSError:
            return []
        return [line[2:].strip() for line in lines if line.startswith("- ")]

    @pyqtProperty("QVariantList", notify=listsChanged)
    def routines(self) -> list:
        try:
            data = json.loads((config.CONFIG_DIR / "routines.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return []
        return [{"name": k, "steps": len(v)} for k, v in data.items() if isinstance(v, list)] if isinstance(data, dict) else []

    @pyqtProperty("QVariantList", notify=listsChanged)
    def history(self) -> list:
        try:
            lines = config.HISTORY_FILE.read_text(encoding="utf-8").splitlines()[-30:]
        except OSError:
            return []
        out = []
        for line in reversed(lines):
            try:
                h = json.loads(line)
            except ValueError:
                continue
            if h.get("text"):
                out.append({"time": str(h.get("t", ""))[11:16], "text": h["text"], "assistant": bool(h.get("assistant"))})
        return out

    @pyqtProperty("QVariantList", notify=checksChanged)
    def checks(self) -> list:
        return self._checks

    @pyqtProperty(bool, notify=checksChanged)
    def checking(self) -> bool:
        return self._checking

    @pyqtProperty("QVariantMap", notify=busyChanged)
    def busy(self) -> dict:
        return self._busy

    # ---- changes ----------------------------------------------------------------------------------------

    def _put(self, key: str, value) -> bool:
        kind = type(getattr(config.Config(), key))
        value = _plain(value)
        if kind is int:
            value = round(value)
        elif kind is float:
            value = round(float(value), 3)
        elif kind is list:
            value = [str(v) for v in value or []]
        if getattr(self.cfg, key) == value:
            return True
        try:
            config.write(key, value)
        except (OSError, ValueError, TypeError) as ex:
            self.said.emit(f"Nie zapisałem ustawienia: {ex}", True)
            self.valuesChanged.emit()
            return False
        setattr(self.cfg, key, value)
        self._mtime = self._stamp()
        self._reload.start()
        return True

    @pyqtSlot(str, "QVariant")
    def set(self, key: str, value) -> None:
        if self._put(key, value):
            self.valuesChanged.emit()

    def _tell_daemon(self) -> None:
        after, self._after_reload = self._after_reload, ""

        def job() -> None:
            if send({"cmd": "reload"}) is None:
                self.said.emit("Zapisane. Zadziała, gdy usługa wystartuje.", False)
            elif after:
                time.sleep(0.4)
                send({"cmd": after})
        threading.Thread(target=job, daemon=True).start()

    @pyqtSlot(str)
    def pickProvider(self, ident: str) -> None:  # noqa: N802
        p = next((p for p in self._providers if p["id"] == ident), None)
        if p is None or not self._put("assistant_provider", ident):
            return
        models = p["models"]
        # WHY sonnet: of Claude's models it answers fast enough for a voice and still gets the job done.
        fast = next((m for m in models if "sonnet" in m["id"]), None) if p["hooks"] else None
        self.pickModel((fast or next((m for m in models if m["default"]), models[0]))["id"])

    @pyqtSlot(str)
    def pickModel(self, ident: str) -> None:  # noqa: N802
        ident = ident.strip()
        if not ident:
            return
        before = dict(o.split("=", 1) for o in self.cfg.assistant_options if "=" in o)
        self._put("assistant_model", ident)
        options = []
        for o in self._model()["options"]:
            choices = [c["id"] for c in o["choices"]]
            # A voice waits for the answer: the least thinking unless something else was chosen.
            value = before.get(o["id"]) if before.get(o["id"]) in choices else "low" if "low" in choices else None
            if value:
                options.append(f"{o['id']}={value}")
        self._put("assistant_options", options)
        self.valuesChanged.emit()

    @pyqtSlot(str, str)
    def pickOption(self, ident: str, value: str) -> None:  # noqa: N802
        rest = [o for o in self.cfg.assistant_options if o.split("=", 1)[0] != ident]
        self.set("assistant_options", [*rest, f"{ident}={value}"])

    @pyqtSlot(str)
    def pickVoice(self, name: str) -> None:  # noqa: N802
        self._after_reload = "voice_sample"
        if (config.VOICES_DIR / f"{name}.onnx").exists():
            self.set("tts_voice", name)

    @pyqtSlot(str, "QVariant")
    def setAndHear(self, key: str, value) -> None:  # noqa: N802
        self._after_reload = "voice_sample"
        self.set(key, value)

    @pyqtSlot(str, bool)
    def useMonitor(self, name: str, on: bool) -> None:  # noqa: N802
        names = [m["id"] for m in self.monitors]
        used = [n for n in names if (n in self.cfg.desk_screens or not self.cfg.desk_screens)]
        used = [n for n in names if (n in used and n != name) or (on and n == name)]
        if not used:
            self.said.emit("Zostaw przynajmniej jeden monitor. Żeby asystent nic nie widział, wyłącz podgląd ekranu.", True)
            self.valuesChanged.emit()
            return
        self.set("desk_screens", [] if used == names else used)

    @pyqtSlot(str, str, str)
    def putPlace(self, old: str, name: str, url: str) -> None:  # noqa: N802
        """Add, change or (with an empty name) remove a page's name."""
        name, url = name.strip(), url.strip()
        if name and "://" not in url:
            url = f"https://{url}"
        places = {}
        for k, v in self.cfg.places.items():
            if k == old:
                if name:
                    places[name] = url
            else:
                places[k] = v
        if name and name not in places:
            places[name] = url
        try:
            config.write_table("places", places)
        except (OSError, ValueError) as ex:
            self.said.emit(f"Nie zapisałem stron: {ex}", True)
            return
        self.cfg.places = places
        self._mtime = self._stamp()
        self._reload.start()
        self.valuesChanged.emit()

    @pyqtSlot(int, str)
    def putMemory(self, index: int, text: str) -> None:  # noqa: N802
        """Change a remembered sentence; -1 adds one, empty text removes it."""
        text, path = " ".join(text.split()), self._memory_file
        try:
            lines = path.read_text(encoding="utf-8").splitlines() if path.exists() else ["# What the user asked to remember", ""]
            at = [i for i, line in enumerate(lines) if line.startswith("- ")]
            if index < 0:
                lines += [f"- {text}"] if text else []
            elif text:
                lines[at[index]] = f"- {text}"
            else:
                del lines[at[index]]
            path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        except (OSError, IndexError) as ex:
            self.said.emit(f"Nie zapisałem pamięci: {ex}", True)
        self.listsChanged.emit()

    @pyqtSlot(str)
    def dropRoutine(self, name: str) -> None:  # noqa: N802
        self._desk({"cmd": "routine", "op": "delete", "name": name}, self.listsChanged.emit)

    @pyqtSlot(str)
    def runRoutine(self, name: str) -> None:  # noqa: N802
        self._desk({"cmd": "routine", "op": "run", "name": name})

    def _desk(self, msg: dict, then=None) -> None:
        def job() -> None:
            reply = send(msg, timeout=30)
            if not reply or not reply.get("ok"):
                self.said.emit(str((reply or {}).get("error") or "Usługa nie działa."), True)
            if then:
                self._later.emit(then)
        threading.Thread(target=job, daemon=True).start()

    # ---- actions ----------------------------------------------------------------------------------------

    @pyqtSlot(str)
    def tell(self, cmd: str) -> None:
        def job() -> None:
            if send({"cmd": cmd, "t": time.time()}) is None:
                self.said.emit("Usługa nie działa. Uruchom ją na stronie Diagnostyka.", True)
        threading.Thread(target=job, daemon=True).start()

    @pyqtSlot()
    def restart(self) -> None:
        def job() -> None:
            ok = subprocess.run(["systemctl", "--user", "restart", "dyktafon.service"], capture_output=True, timeout=30).returncode == 0
            self.said.emit("Usługa uruchomiona ponownie." if ok else "Usługa nie wystartowała: zajrzyj do logu.", not ok)
            time.sleep(1.5)
            self._later.emit(self.check)
        threading.Thread(target=job, daemon=True).start()

    @pyqtSlot(str)
    def copy(self, text: str) -> None:
        QGuiApplication.clipboard().setText(text)
        self.said.emit("Skopiowane.", False)

    @pyqtSlot(str)
    def open(self, what: str) -> None:
        path = {"config": config.CONFIG_FILE, "log": config.STATE_DIR / "dyktafon.log", "clips": config.STATE_DIR / "clips",
                "about_me": Path(self.cfg.assistant_project).expanduser() / "CLAUDE.local.md", "readme": config.REPO / "README.md"}[what]
        subprocess.Popen(["xdg-open", str(path)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    @pyqtSlot(str, str)
    def download(self, kind: str, name: str) -> None:
        if name in self._busy:
            return
        self._set_busy(name, "Pobieram…")
        folder = config.VOICES_DIR if kind == "voice" else self.cfg.models_path

        def size() -> int:
            return sum(f.stat().st_size for f in folder.rglob("*") if f.is_file() and not f.is_symlink()) if folder.exists() else 0

        start, done = size(), threading.Event()

        def watch() -> None:
            while not done.wait(1):
                try:
                    self._later.emit(lambda mb=(size() - start) / 1e6: self._set_busy(name, f"{mb:.0f} MB"))
                except OSError:
                    pass

        def job() -> None:
            try:
                fetch.voice(name) if kind == "voice" else fetch.whisper(self.cfg, name)
                self.said.emit(f"Pobrane: {name}.", False)
            except (OSError, ValueError) as ex:
                self.said.emit(f"Nie pobrałem {name}: {ex}", True)
            done.set()
            self._later.emit(lambda: (self._set_busy(name, None), self.listsChanged.emit()))
        threading.Thread(target=watch, daemon=True).start()
        threading.Thread(target=job, daemon=True).start()

    def _set_busy(self, name: str, text: str | None) -> None:
        self._busy = {k: v for k, v in self._busy.items() if k != name} | ({name: text} if text else {})
        self.busyChanged.emit()

    @pyqtSlot()
    def check(self) -> None:
        if self._checking:
            return
        self._checking = True
        self.checksChanged.emit()

        def job() -> None:
            found = [asdict(c) for c in doctor.run()]

            def show() -> None:
                self._checks, self._checking = found, False
                self.checksChanged.emit()
            self._later.emit(show)
        threading.Thread(target=job, daemon=True).start()

    @pyqtSlot(int, int, result=str)
    def keyName(self, key: int, modifiers: int) -> str:  # noqa: N802
        """The shortcut for pressed keys, "" while only modifiers are down."""
        if key in (Qt.Key.Key_Control, Qt.Key.Key_Shift, Qt.Key.Key_Alt, Qt.Key.Key_Meta, Qt.Key.Key_AltGr, Qt.Key.Key_Super_L,
                   Qt.Key.Key_Super_R, Qt.Key.Key_unknown, 0):
            return ""
        if not modifiers & ~Qt.KeyboardModifier.ShiftModifier.value and key < 0x01000000:
            self.said.emit("Sam znak przestałby się dać wpisać. Dodaj Ctrl, Alt albo Meta (klawisz Windows).", True)
            return ""
        return QKeySequence(modifiers & ~Qt.KeyboardModifier.KeypadModifier.value | key).toString(QKeySequence.SequenceFormat.PortableText)

    @pyqtSlot(bool)
    def recordKeys(self, on: bool) -> None:  # noqa: N802
        if on != self._recording:
            self._recording = on
            send({"cmd": "record_keys", "on": on}, timeout=1)

    @pyqtSlot(float, result=str)
    def wing(self, lift: float) -> str:
        return icons.wing(lift)

    @pyqtProperty(str, constant=True)
    def tail(self) -> str:
        return icons.TAIL

    # ---- keeping up ---------------------------------------------------------------------------------------

    @staticmethod
    def _stamp() -> float:
        try:
            return config.CONFIG_FILE.stat().st_mtime
        except OSError:
            return 0

    def poll(self) -> None:
        if self._stamp() != self._mtime:  # the tray, the assistant's voice or an editor changed it
            self._mtime = self._stamp()
            cfg, err = config.load()
            if not err or "nieznane" in err:
                self.cfg = cfg
                self.valuesChanged.emit()
        if self._polling:
            return
        self._polling = True

        def job() -> None:
            st = send({"cmd": "status"}, timeout=1) or {}
            self._later.emit(lambda: self._show(st))
        threading.Thread(target=job, daemon=True).start()

    def _show(self, st: dict) -> None:
        self._polling = False
        # Quick steps while something moves, so that the wings follow the voice.
        self._poll.setInterval(80 if st.get("recording") else 1000)
        new = {**st, "alive": bool(st)}
        if new != self._status:
            fresh = (new.get("last") or {}).get("text") != (self._status.get("last") or {}).get("text")
            self._status = new
            self.statusChanged.emit()
            if fresh:
                self.listsChanged.emit()


def engine(page: str = "") -> tuple[QQmlApplicationEngine, Window]:
    QQuickStyle.setStyle("Basic")
    back = Window(page)
    eng = QQmlApplicationEngine()
    eng.rootContext().setContextProperty("app", back)
    eng.load(QUrl.fromLocalFile(str(QML / "Main.qml")))
    return eng, back


def main(page: str = "") -> int:
    # Only one window: a second start brings the first one to the front.
    title = f"{brand.NAME}: ustawienia"
    for w in (send({"cmd": "windows"}, timeout=3) or {}).get("windows") or []:
        if w.get("title") == title:
            send({"cmd": "window", "query": w["id"], "action": "focus"}, timeout=3)
            return 0
    logging.basicConfig(level=logging.INFO, stream=sys.stderr)
    app = QGuiApplication(sys.argv[:1])
    app.setApplicationName("dyktafon-settings")
    app.setApplicationDisplayName("")
    app.setDesktopFileName("dyktafon")
    app.setWindowIcon(QIcon(str(config.REPO / "assets/logo.svg")))
    eng, back = engine(page)
    if not eng.rootObjects():
        return 1
    code = app.exec()
    back.recordKeys(False)
    del eng
    return code
