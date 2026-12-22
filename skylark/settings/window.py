"""What the settings window knows and does; qml/ draws it."""

from __future__ import annotations

import json
import logging
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, fields
from pathlib import Path

from PyQt6.QtCore import QCoreApplication, QObject, Qt, QTimer, QTranslator, QUrl, pyqtProperty, pyqtSignal, pyqtSlot
from PyQt6.QtGui import QFontDatabase, QGuiApplication, QIcon, QKeySequence
from PyQt6.QtQml import QJSValue, QQmlApplicationEngine
from PyQt6.QtQuickControls2 import QQuickStyle

from skylark import languages
from skylark import paths
from skylark.speech import audio
from skylark import brand
from skylark.desktop import browser
from skylark import config
from skylark.setup import doctor
from skylark.setup import downloads as fetch
from skylark.speech import gpu
from skylark import i18n
from skylark import icons
from skylark.input import solaar as mouse
from skylark.assistant import t3
from skylark.client import send
from skylark.i18n import into

log = logging.getLogger("skylark.settings")

QML = Path(__file__).with_name("qml")
# What Whisper is asked to listen for; shown translated.
LANGUAGES = {"en": "English", "pl": "Polish", "de": "German", "uk": "Ukrainian", "cs": "Czech", "es": "Spanish", "fr": "French", "it": "Italian"}
# The sky before sunrise: night blue, haze, the warm line on the horizon.
LIGHT = {"bg": "#F3F5FA", "panel": "#FFFFFF", "line": "#E2E6F0", "field": "#F3F5FA", "ink": "#151B34", "soft": "#5C6582",
         "stroke": "#7E87A3", "accent": "#B84432", "accentInk": "#FFFFFF", "main": "#26326B", "mainInk": "#FFFFFF", "hover": "#E9EDF6",
         "good": "#167A55", "warn": "#8F5500", "bad": "#C23B3B", "badInk": "#FFFFFF", "fresh": "#0B7F69", "more": "#2A72C4", "work": "#7354D6"}
DARK = {"bg": "#10142A", "panel": "#181D38", "line": "#2A3155", "field": "#10142A", "ink": "#EEF0FA", "soft": "#9DA6C8",
        "stroke": "#626C96", "accent": "#F0866F", "accentInk": "#23100B", "main": "#FFC08A", "mainInk": "#2A1608", "hover": "#222849",
        "good": "#4CD3A0", "warn": "#FFB84D", "bad": "#FF8080", "badInk": "#2B0B0B", "fresh": "#12A88C", "more": "#3E8FEA", "work": "#8B6FE8"}


def tr(text: str, **values) -> str:
    """WHY str(): QML gets a str's subclass as an object without a string's methods."""
    return str(i18n.tr(text, **values))


def _plain(value):
    return value.toVariant() if isinstance(value, QJSValue) else value


class Window(QObject):
    valuesChanged = pyqtSignal()
    statusChanged = pyqtSignal()
    themeChanged = pyqtSignal()
    listsChanged = pyqtSignal()
    checksChanged = pyqtSignal()
    busyChanged = pyqtSignal()
    wordsChanged = pyqtSignal()  # another language
    screensChanged = pyqtSignal()
    said = pyqtSignal(str, bool)  # a line at the bottom; True = something went wrong
    _later = pyqtSignal(object)  # run this in the window's thread

    def __init__(self, page: str) -> None:
        super().__init__()
        self._page = page
        self.engine: QQmlApplicationEngine | None = None
        self.cfg, err = config.load()
        self._words = i18n.current()
        self._translator: QTranslator | None = None
        self._translate()
        self._mics: list[tuple[str, str]] = []
        self._buttons: list[tuple[str, str]] = []
        self._status: dict = {}
        self._checks: list[dict] = []
        self._checking = False
        self._recording = False
        self._busy: dict[str, str] = {}
        self._providers = t3.providers()
        self._later.connect(lambda job: job())
        QGuiApplication.styleHints().colorSchemeChanged.connect(lambda _s: self.themeChanged.emit())
        for signal in (QGuiApplication.instance().screenAdded, QGuiApplication.instance().screenRemoved):
            signal.connect(lambda _s: self.screensChanged.emit())
        # One at a time and in order: keys must not stay blocked because "off" overtook "on".
        self._keys = ThreadPoolExecutor(1)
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
        threading.Thread(target=self._find_mics, daemon=True).start()
        QTimer.singleShot(1500, self.check)  # what needs a hand shows on every page
        self.poll()

    def _find_mics(self) -> None:
        found = audio.microphones()
        self._later.emit(lambda: (setattr(self, "_mics", found), self.listsChanged.emit()))

    def _translate(self) -> None:
        """qsTr() in qml/ takes its texts from the same catalogue as the rest of the program."""
        if self._translator:
            QCoreApplication.removeTranslator(self._translator)
        self._qm, self._translator = i18n.compiled_for_qt(i18n.current()), QTranslator(self)
        self._translator.loadFromData(self._qm)
        QCoreApplication.installTranslator(self._translator)

    def _changed(self) -> None:
        """The settings are different: so may be the language."""
        i18n.use(self.cfg.ui_language)
        if self._words != i18n.current():
            self._words = i18n.current()
            self._translate()
            for signal in (self.wordsChanged, self.listsChanged, self.checksChanged, self.screensChanged):
                signal.emit()
            if self.engine:
                self.engine.retranslate()
        self.valuesChanged.emit()

    # ---- what the window shows ------------------------------------------------------------------------

    @pyqtProperty(str, constant=True)
    def name(self) -> str:
        return brand.NAME

    @pyqtProperty(str, notify=wordsChanged)
    def tagline(self) -> str:
        return tr(brand.TAGLINE)

    @pyqtProperty(str, notify=wordsChanged)
    def point(self) -> str:
        """What stands before the decimals."""
        return i18n.number(0)[1]

    @pyqtProperty(str, constant=True)
    def version(self) -> str:
        return brand.VERSION

    @pyqtProperty(str, notify=wordsChanged)
    def title(self) -> str:
        return tr("{name}: settings", name=brand.NAME)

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

    @pyqtProperty("QVariantList", notify=wordsChanged)
    def programLanguages(self) -> list:  # noqa: N802
        names = languages.available()
        return [{"id": "auto", "label": tr("As in the system ({language})", language=names[i18n.system_language()])},
                *({"id": k, "label": v} for k, v in names.items())]

    @pyqtProperty("QVariantList", notify=wordsChanged)
    def languages(self) -> list:
        same = tr(LANGUAGES.get(self.cfg.ui, "English"))
        return [{"id": "", "label": tr("As in the program ({language})", language=same)},
                *sorted(({"id": k, "label": tr(v)} for k, v in LANGUAGES.items()), key=lambda o: o["label"]),
                {"id": "auto", "label": tr("Detect it each time")}]

    @pyqtProperty("QVariantList", notify=listsChanged)
    def microphones(self) -> list:
        found = [{"id": "", "label": tr("System default")}, *({"id": k, "label": v} for k, v in self._mics)]
        if self._mics and self.cfg.microphone not in [m["id"] for m in found]:
            found.append({"id": self.cfg.microphone, "label": tr("Unplugged: the default is used")})
        return found

    @pyqtProperty("QVariantMap", notify=listsChanged)
    def mouse(self) -> dict:
        """The Logitech button through Solaar: nothing of it shows without Solaar."""
        now = mouse.button()
        return {"solaar": bool(now) or mouse.installed(), "button": now,
                "found": [{"id": f"{d}\n{k}", "label": f"{k} · {d}"} for d, k in self._buttons]}

    @pyqtProperty("QVariantList", constant=True)
    def searchEngines(self) -> list:  # noqa: N802
        names = {"duckduckgo": "DuckDuckGo"}
        found = [{"id": k, "label": names.get(k, k.capitalize())} for k in config.SEARCH_ENGINES]
        own = self.cfg.search_engine
        return found if own in config.SEARCH_ENGINES else [*found, {"id": own, "label": own.split("/")[2] if own.count("/") > 1 else own}]

    @pyqtProperty("QVariantMap", notify=valuesChanged)
    def style(self) -> dict:
        """The style hint: the user's own, and the one used without it."""
        own = self.cfg.prompt if self.cfg.prompt not in config.STYLE.values() else ""
        return {"own": own, "usual": "" if own else self.cfg.style}

    @pyqtProperty("QVariantList", notify=valuesChanged)
    def providers(self) -> list:
        found = [{"id": p["id"], "label": p["label"] + ("" if p["ready"] else tr(" (not signed in)"))} for p in self._providers]
        if self.cfg.assistant_provider not in [p["id"] for p in found]:
            found.append({"id": self.cfg.assistant_provider, "label": tr("{name} (not in T3 Code)", name=self.cfg.assistant_provider)})
        return found

    def _provider(self) -> dict:
        return next((p for p in self._providers if p["id"] == self.cfg.assistant_provider), {"models": [], "hooks": False, "label": ""})

    def _model(self) -> dict:
        return next((m for m in self._provider()["models"] if m["id"] == self.cfg.assistant_model), {"options": []})

    @pyqtProperty("QVariantList", notify=valuesChanged)
    def models(self) -> list:
        found = [{"id": m["id"], "label": m["label"]} for m in self._provider()["models"]]
        if self.cfg.assistant_model not in [m["id"] for m in found]:
            found.append({"id": self.cfg.assistant_model, "label": tr("{name} (typed in)", name=self.cfg.assistant_model)})
        return found

    @pyqtProperty("QVariantList", notify=valuesChanged)
    def modelOptions(self) -> list:  # noqa: N802
        chosen = dict(o.split("=", 1) for o in self.cfg.assistant_options if "=" in o)
        return [{**o, "value": chosen.get(o["id"], o["default"])} for o in self._model()["options"]]

    @pyqtProperty(str, notify=valuesChanged)
    def providerNote(self) -> str:  # noqa: N802
        p = self._provider()
        if not p["label"]:
            return tr("T3 Code does not have this provider. Switch it on and sign in there: Settings → Providers.")
        if p["hooks"]:
            return ""
        return tr("{name} hears “stop” and corrections only when it next uses the desktop, and its terminal commands "
                  "do not ask for consent.", name=p["label"])

    @pyqtProperty("QVariantList", notify=listsChanged)
    def voices(self) -> list:
        have = {p.stem for p in paths.VOICES_DIR.glob("*.onnx")}
        names = {k: label for k, (_, label, _u) in fetch.VOICES.items()}

        def name(n: str) -> str:  # "pl_PL-zenski_wg_glos-medium" -> "Zenski wg glos"
            middle = n.split("-")[1:2] or [n]
            return names.get(n) or middle[0].replace("_", " ").capitalize() or n

        lang = {k: code for k, (code, _l, _u) in fetch.VOICES.items()}
        current = self.cfg.voice_path.stem
        rows = [*fetch.VOICES, *sorted(have - set(fetch.VOICES)), *([current] if current not in have | set(fetch.VOICES) else [])]
        return [{"id": n, "label": name(n), "lang": tr(LANGUAGES.get(code := lang.get(n, n.split("_")[0]), code)), "code": code,
                 "installed": n in have or (n == current and self.cfg.voice_path.exists())} for n in rows]

    @pyqtProperty("QVariantMap", notify=valuesChanged)
    def voice(self) -> dict:
        """The voice in use; ``id`` is "" when it follows the language."""
        name = self.cfg.voice_path.stem
        return {"id": name if self.cfg.tts_voice else "", "name": name, "language": self.cfg.user_language,
                "label": next((v["label"] for v in self.voices if v["id"] == name), name), "installed": self.cfg.voice_path.exists()}

    @pyqtProperty("QVariantList", notify=listsChanged)
    def whisperModels(self) -> list:  # noqa: N802
        note = {"large-v3": tr("the most accurate"), "large-v3-turbo": tr("the fastest"), "large-v2": tr("older")}
        return [{"id": n, "label": n, "note": note[n], "gb": fetch.MODEL_SIZE_GB[n], "vram": config.MODEL_VRAM_GB[n],
                 "installed": self.cfg.model_path(n) is not None} for n in config.MODEL_REPOS]

    @pyqtProperty(str, notify=wordsChanged)
    def gpuText(self) -> str:  # noqa: N802
        how, vram = gpu.runtime(self.cfg.gpu_runtime), gpu.vram_gb()
        if how is None:
            return tr("There is no AMD card with ROCm and no NVIDIA card. Whisper runs on the processor.")
        kind = "AMD (ROCm)" if how == "podman" else "NVIDIA (CUDA)"
        return kind + (tr(", {size:.0f} GB of memory", size=vram[1]) if vram else "")

    @pyqtProperty("QVariantList", notify=screensChanged)
    def monitors(self) -> list:
        return [{"id": s.name(), "label": f"{s.manufacturer()} {s.model()}".strip() or s.name(),
                 "size": f"{round(s.geometry().width() * s.devicePixelRatio())} × {round(s.geometry().height() * s.devicePixelRatio())}",
                 "x": s.geometry().x(), "y": s.geometry().y(), "w": s.geometry().width(), "h": s.geometry().height()}
                for s in QGuiApplication.screens()]

    @pyqtProperty("QVariantList", notify=wordsChanged)
    def browsers(self) -> list:
        default = browser.default_browser()
        return [{"id": "auto", "label": tr("The default one ({name})", name=default.label) if default else tr("The system's default")},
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
            data = json.loads((paths.CONFIG_DIR / "routines.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return []
        if not isinstance(data, dict):
            return []

        def short(step) -> str:
            keys = ("app", "window", "query", "url", "name", "text", "combo", "level", "seconds")
            return next((str(step[k]) for k in keys if step.get(k) not in (None, "")), "") if isinstance(step, dict) else ""
        return [{"name": k, "steps": " · ".join(dict.fromkeys(s for s in map(short, v) if s))} for k, v in data.items() if isinstance(v, list)]

    @pyqtProperty("QVariantList", notify=listsChanged)
    def history(self) -> list:
        try:
            lines = paths.HISTORY_FILE.read_text(encoding="utf-8").splitlines()[-30:]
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
        return [{k: str(into(v, i18n.current())) for k, v in c.items()} for c in self._checks]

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
            self.said.emit(tr("The setting was not saved: {error}", error=ex), True)
            self._changed()
            return False
        setattr(self.cfg, key, value)
        self._mtime = self._stamp()
        self._reload.start()
        return True

    @pyqtSlot(str, "QVariant")
    def set(self, key: str, value) -> None:
        spoken = self.cfg.user_language
        if self._put(key, value):
            self._changed()
            if self.cfg.user_language != spoken:
                self._voice_for(spoken)

    def _voice_for(self, before: str) -> None:
        """Another language is spoken: the voice of the one before would read it badly."""
        if self.cfg.tts_voice and self.cfg.voice_language == before:
            self._put("tts_voice", "")
        self._changed()
        voice = self.voice
        if self.cfg.tts_enabled and not voice["installed"] and voice["name"] in fetch.VOICES:
            self.said.emit(tr("Downloading the voice {name}.", name=voice["label"]), False)
            self.download("voice", voice["name"])

    def _tell_daemon(self) -> None:
        after, self._after_reload = self._after_reload, ""

        def job() -> None:
            if send({"cmd": "reload"}) is None:
                self.said.emit(tr("Saved. It will work once the service runs."), False)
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
        self._changed()

    @pyqtSlot(str, str)
    def pickOption(self, ident: str, value: str) -> None:  # noqa: N802
        rest = [o for o in self.cfg.assistant_options if o.split("=", 1)[0] != ident]
        self.set("assistant_options", [*rest, f"{ident}={value}"])

    @pyqtSlot(str)
    def pickVoice(self, name: str) -> None:  # noqa: N802
        """A voice's name, or "" for the one that goes with the language."""
        wanted = name or config.default_voice(self.cfg.user_language)
        if (paths.VOICES_DIR / f"{wanted}.onnx").exists():
            self.setAndHear("tts_voice", name)
        elif not name:
            self.set("tts_voice", "")
            self.download("voice", wanted)

    @pyqtSlot(str, "QVariant")
    def setAndHear(self, key: str, value) -> None:  # noqa: N802
        self._after_reload = "sound_sample" if key == "sound_volume" else "voice_sample"
        self.set(key, value)

    @pyqtSlot(str, bool)
    def useMonitor(self, name: str, on: bool) -> None:  # noqa: N802
        names = [m["id"] for m in self.monitors]
        used = [n for n in names if (n in self.cfg.desk_screens or not self.cfg.desk_screens)]
        used = [n for n in names if (n in used and n != name) or (on and n == name)]
        if not used:
            self.said.emit(tr("Leave at least one monitor. To let the assistant see nothing, switch off “Seeing the screen”."), True)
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
            self.said.emit(tr("The pages were not saved: {error}", error=ex), True)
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
            self.said.emit(tr("The memory was not saved: {error}", error=ex), True)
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
                self.said.emit(str((reply or {}).get("error") or tr("The service is not running.")), True)
            if then:
                self._later.emit(then)
        threading.Thread(target=job, daemon=True).start()

    # ---- actions ----------------------------------------------------------------------------------------

    @pyqtSlot(str)
    def tell(self, cmd: str) -> None:
        def job() -> None:
            if send({"cmd": cmd, "t": time.time()}) is None:
                self.said.emit(tr("The service is not running. Start it on the Diagnostics page."), True)
        threading.Thread(target=job, daemon=True).start()

    @pyqtSlot()
    def restart(self) -> None:
        if "service" in self._busy:
            return
        self._set_busy("service", tr("Starting…"))

        def job() -> None:
            try:
                ok = subprocess.run(["systemctl", "--user", "restart", "skylark.service"], capture_output=True, timeout=30).returncode == 0
            except (OSError, subprocess.TimeoutExpired):
                ok = False
            time.sleep(1.5)
            self.said.emit(tr("The service has started again.") if ok else tr("The service did not start: look into the log."), not ok)
            self._later.emit(lambda: (self._set_busy("service", None), self.check()))
        threading.Thread(target=job, daemon=True).start()

    def _on_mouse(self, job) -> None:
        """Solaar takes seconds: it asks every device."""
        if "mouse" in self._busy:
            return
        self._set_busy("mouse", tr("One moment…"))

        def run() -> None:
            try:
                job()
            except (OSError, ValueError, subprocess.SubprocessError) as ex:
                self.said.emit(tr("Solaar: {error}", error=ex), True)
            self._later.emit(lambda: (self._set_busy("mouse", None), self.listsChanged.emit()))
        threading.Thread(target=run, daemon=True).start()

    @pyqtSlot()
    def findButtons(self) -> None:  # noqa: N802
        def job() -> None:
            self._buttons = mouse.buttons()
            if not self._buttons:
                self.said.emit(tr("Solaar sees no mouse with a button to hand over."), True)
        self._on_mouse(job)

    @pyqtSlot(str)
    def useButton(self, which: str) -> None:  # noqa: N802
        """A mouse and its button, as in ``mouse``; "" gives the button back."""
        self._on_mouse(lambda: mouse.connect(*which.split("\n")) if which else mouse.disconnect())

    @pyqtSlot(str)
    def copy(self, text: str) -> None:
        QGuiApplication.clipboard().setText(text)
        self.said.emit(tr("Copied."), False)

    @pyqtSlot()
    def openMouseSettings(self) -> None:  # noqa: N802
        try:
            subprocess.Popen(["systemsettings", "kcm_mouse"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except OSError as ex:
            self.said.emit(str(ex), True)

    @pyqtSlot(str)
    def open(self, what: str) -> None:
        path = {"config": paths.CONFIG_FILE, "log": paths.STATE_DIR / "skylark.log", "clips": paths.STATE_DIR / "clips",
                "about_me": Path(self.cfg.assistant_project).expanduser() / "CLAUDE.local.md",
                "readme": next(p for lang in (f".{i18n.current()}", "") if (p := paths.REPOSITORY / f"README{lang}.md").exists())}[what]
        subprocess.Popen(["xdg-open", str(path)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    @pyqtSlot(str, str)
    def download(self, kind: str, name: str) -> None:
        if name in self._busy:
            return
        self._set_busy(name, tr("Downloading…"))
        folder = paths.VOICES_DIR if kind == "voice" else self.cfg.models_path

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
                if kind == "voice":  # chosen by hand, or already the one for the language: heard at once
                    self._later.emit(lambda: self.pickVoice("" if self.voice["id"] == "" and self.voice["name"] == name else name))
                    self._later.emit(lambda: (setattr(self, "_after_reload", "voice_sample"), self._reload.start()))
                else:
                    self.said.emit(tr("The model {name} is here.", name=name), False)
            except (OSError, ValueError) as ex:
                self.said.emit(tr("{name} was not downloaded: {error}", name=name, error=ex), True)
            done.set()
            self._later.emit(lambda: (self._set_busy(name, None), self.listsChanged.emit(), self.valuesChanged.emit()))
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
            self.said.emit(tr("You could no longer type that character. Add Ctrl, Alt or Meta (the Windows key)."), True)
            return ""
        return QKeySequence(modifiers & ~Qt.KeyboardModifier.KeypadModifier.value | key).toString(QKeySequence.SequenceFormat.PortableText)

    @pyqtSlot(bool)
    def recordKeys(self, on: bool) -> None:  # noqa: N802
        if on != self._recording:
            self._recording = on
            self._keys.submit(send, {"cmd": "record_keys", "on": on}, timeout=1)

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
            return paths.CONFIG_FILE.stat().st_mtime
        except OSError:
            return 0

    def poll(self) -> None:
        if self._stamp() != self._mtime:  # the tray, the assistant's voice or an editor changed it
            self._mtime = self._stamp()
            cfg, err = config.load()
            if not err or isinstance(err, config.Unknown):
                self.cfg = cfg
            self._changed()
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
    back.engine = eng
    eng.rootContext().setContextProperty("app", back)
    eng.load(QUrl.fromLocalFile(str(QML / "Main.qml")))
    return eng, back


def main(page: str = "") -> int:
    # Only one window: a second start brings the first one to the front.
    titles = {i18n.tr_in(code, "{name}: settings", name=brand.NAME) for code in languages.available()}
    for w in (send({"cmd": "windows"}, timeout=3) or {}).get("windows") or []:
        if w.get("title") in titles:
            send({"cmd": "window", "query": w["id"], "action": "focus"}, timeout=3)
            return 0
    logging.basicConfig(level=logging.INFO, stream=sys.stderr)
    app = QGuiApplication(sys.argv[:1])
    app.setApplicationName("skylark-settings")
    app.setApplicationDisplayName("")
    app.setDesktopFileName("skylark")
    app.setWindowIcon(QIcon(str(paths.REPOSITORY / "assets/logo.svg")))
    eng, back = engine(page)
    if not eng.rootObjects():
        return 1
    code = app.exec()
    back.recordKeys(False)
    del eng
    return code
