"""Is everything here that dictation and the assistant need? ``dyktafon doctor`` and the settings
window show the same list: each check says what is wrong and how to put it right.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from collections.abc import Callable, Iterator
from dataclasses import asdict, dataclass
from pathlib import Path

from . import config, gpu, t3

RPMS = ("python3-pyqt6", "python3-evdev", "python3-numpy", "python3-pillow", "python3-gobject", "at-spi2-core",
        "qt6-qtdeclarative", "layer-shell-qt", "pipewire-utils", "wl-clipboard", "libnotify")
# command, package: any build of these will do.
COMMANDS = (("uv", "uv"), ("ffmpeg", "ffmpeg-free"), ("yt-dlp", "yt-dlp"))


@dataclass
class Check:
    group: str  # "core" (dictation) | "gpu" | "assistant" | "extra"
    title: str
    state: str  # "ok" | "warn" (works, with a limit) | "fail"
    detail: str = ""
    fix: str = ""


def _run(*argv: str, timeout: float = 10) -> str | None:
    try:
        r = subprocess.run(argv, capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return r.stdout.strip() if r.returncode == 0 else None


def _session() -> Iterator[Check]:
    kde = "KDE" in os.environ.get("XDG_CURRENT_DESKTOP", "") or bool(_run("pgrep", "-x", "kwin_wayland"))
    wayland = os.environ.get("XDG_SESSION_TYPE") == "wayland" or bool(os.environ.get("WAYLAND_DISPLAY")) or bool(
        _run("pgrep", "-x", "kwin_wayland"))
    yield Check("core", "KDE Plasma na Waylandzie", "ok" if kde and wayland else "fail",
                "" if kde and wayland else "Okna, zrzuty i nakładki działają tylko w KWin na Waylandzie.")


def missing_packages() -> list[str]:
    """The Fedora packages that are not installed; ``install.sh --system`` installs these."""
    missing = [p for p in RPMS if _run("rpm", "-q", "--whatprovides", p) is None]
    return missing + [pkg for cmd, pkg in COMMANDS if not shutil.which(cmd)]


def _packages() -> Iterator[Check]:
    if not shutil.which("rpm"):
        yield Check("core", "Pakiety systemowe", "warn", f"To nie Fedora: sprawdź sam odpowiedniki {', '.join(RPMS)}.")
        return
    missing = missing_packages()
    yield Check("core", "Pakiety systemowe", "fail" if missing else "ok", f"Brakuje: {', '.join(missing)}" if missing else "",
                "./install.sh --system" if missing else "")


def _typing() -> Iterator[Check]:
    ok = os.access("/dev/uinput", os.W_OK)
    yield Check("core", "Pisanie i klikanie (/dev/uinput)", "ok" if ok else "fail",
                "" if ok else "Bez dostępu tekst się nie wpisze.",
                "" if ok else "./install.sh --system")
    layouts = (_run("kreadconfig6", "--file", "kxkbrc", "--group", "Layout", "--key", "LayoutList") or "").split(",")
    if layouts == [""]:  # KDE was never told: the system's layout
        layouts = [line.split(":", 1)[1].strip().split(",")[0] for line in (_run("localectl", "status") or "").splitlines()
                   if "X11 Layout" in line] or [""]
    if layouts != [""]:
        ok = layouts[0] == "pl"
        yield Check("core", "Układ klawiatury", "ok" if ok else "warn",
                    "" if ok else f"Pierwszy układ to „{layouts[0]}”. Tekst idzie układem polskim (programisty): w innym "
                                  "litery z ogonkami i część znaków wyjdą źle.",
                    "" if ok else "Ustawienia systemowe → Klawiatura → Układy: dodaj polski i ustaw go jako pierwszy")


def _trigger(cfg: config.Config) -> Iterator[Check]:
    keys_ = [s for s in (cfg.shortcut_dictate, cfg.shortcut_new, cfg.shortcut_continue) if s]
    solaar = (Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "solaar/rules.yaml")
    try:
        mouse = "dyktafon" in solaar.read_text(encoding="utf-8")
    except OSError:
        mouse = False
    if not keys_ and not mouse:
        yield Check("core", "Jak zacząć mówić", "fail", "Nie ma ani skrótu klawiszowego, ani przycisku myszy.",
                    "dyktafon set shortcut_dictate 'Meta+Alt+Space'")
        return
    yield Check("core", "Jak zacząć mówić", "ok", " · ".join([*(["przycisk myszy (Solaar)"] if mouse else []), *keys_]))
    if mouse and cfg.assistant_enabled and not (cfg.shortcut_new and cfg.shortcut_continue):
        from evdev import ecodes, list_devices, InputDevice

        def is_keyboard(path: str) -> bool:
            try:
                dev = InputDevice(path)
            except OSError:
                return False
            with_ctrl = ecodes.KEY_LEFTCTRL in dev.capabilities().get(ecodes.EV_KEY, []) and not dev.name.startswith("dyktafon-")
            dev.close()
            return with_ctrl

        ok = any(is_keyboard(p) for p in list_devices())
        yield Check("assistant", "Ctrl i Shift z przyciskiem myszy", "ok" if ok else "warn",
                    "" if ok else "Nie widzę klawiatury, więc przycisk myszy tylko dyktuje. Ustaw osobne skróty dla asystenta "
                                  "albo dopuść odczyt klawiatury (każdy Twój program będzie mógł wtedy czytać klawisze).",
                    "" if ok else "dyktafon set shortcut_new 'Meta+Alt+N'; dyktafon set shortcut_continue 'Meta+Alt+M'")


def _whisper(cfg: config.Config) -> Iterator[Check]:
    python = Path(cfg.cpu_python).expanduser()
    ok = python.exists()
    yield Check("core", "Whisper na procesorze", "ok" if ok else "fail", "" if ok else f"Brak {python}", "" if ok else "./install.sh")
    have = cfg.model_path(cfg.cpu_model) is not None
    yield Check("core", f"Model {cfg.cpu_model}", "ok" if have else "fail", "" if have else f"Nie ma go w {cfg.models_dir}",
                "" if have else f"dyktafon fetch whisper {cfg.cpu_model}")
    if cfg.mode == "cpu":
        return
    how = gpu.runtime(cfg.gpu_runtime)
    if how is None:
        yield Check("gpu", "Whisper na karcie graficznej", "warn", "Nie ma karty AMD z ROCm ani NVIDIA: zostaje procesor (~4 s na zdanie).")
        return
    if how == "podman":
        ready = gpu.image_exists(cfg.image)
        what = f"obrazu {cfg.image}"
    else:
        ready = gpu.cuda_env(python) is not None
        what = "bibliotek CUDA"
    vram = gpu.vram_gb()
    size = f"{vram[1]:.0f} GB VRAM" if vram else ""
    yield Check("gpu", "Whisper na karcie graficznej", "ok" if ready else "warn",
                size if ready else f"Karta jest ({size or 'NVIDIA'}), ale brakuje {what}: zostaje procesor.", "" if ready else "./install.sh --gpu")
    for name in dict.fromkeys([cfg.gpu_model, cfg.gpu_fallback_model]):
        if ready and name and cfg.model_path(name) is None:
            yield Check("gpu", f"Model {name}", "warn", "Nie jest pobrany.", f"dyktafon fetch whisper {name}")


def _voice(cfg: config.Config) -> Iterator[Check]:
    if not cfg.tts_enabled:
        return
    python = Path(cfg.tts_python).expanduser()
    if not python.exists():
        yield Check("assistant", "Głos asystenta", "warn", "Brak Pipera: asystent będzie tylko pisał.", "./install.sh")
    elif not cfg.voice_path.exists():
        yield Check("assistant", "Głos asystenta", "warn", f"Brak głosu {cfg.voice_path.stem}.", f"dyktafon fetch voice {cfg.voice_path.stem}")
    else:
        yield Check("assistant", "Głos asystenta", "ok", cfg.voice_path.stem)


def _assistant(cfg: config.Config) -> Iterator[Check]:
    if not cfg.assistant_enabled:
        return
    cmd = t3.cli(cfg)
    if not cmd:
        yield Check("assistant", "T3 Code", "warn", "Nie ma polecenia t3: dyktowanie działa, asystent nie.",
                    "Zainstaluj T3 Code (https://t3.codes), zaloguj dostawcę i uruchom ./install.sh")
        return
    project = Path(cfg.assistant_project).expanduser()
    if not (project / "CLAUDE.md").exists():
        yield Check("assistant", "Projekt asystenta", "fail", f"{project} to nie folder asystent/ z tego repo.",
                    f"dyktafon set assistant_project {config.REPO / 'asystent'}")
    else:
        known = _run(cmd, "thread", "list", "--json", "--project", str(project), timeout=20)
        yield Check("assistant", "Projekt asystenta w T3 Code", "ok" if known is not None else "warn",
                    str(project) if known is not None else "T3 Code nie działa albo nie zna projektu.",
                    "" if known is not None else f"Uruchom T3 Code, potem: {cmd} project add --title 'Asystent głosowy' {project}")
    found = t3.providers()
    provider = next((p for p in found if p["id"] == cfg.assistant_provider), None)
    if not found:
        yield Check("assistant", "Dostawca i model", "warn", "Nie umiem odczytać listy z T3 Code; wpisane nazwy pójdą bez sprawdzenia.")
        provider = {"label": cfg.assistant_provider, "hooks": cfg.assistant_provider in t3.HOOKED}
    elif provider is None or not provider["ready"]:
        yield Check("assistant", "Dostawca", "fail", f"{cfg.assistant_provider} jest w T3 Code wyłączony albo niezalogowany. "
                    f"Gotowe: {', '.join(p['id'] for p in found if p['ready']) or 'żaden'}.",
                    "dyktafon settings → Asystent, albo zaloguj go w T3 Code (Settings → Providers)")
        return
    else:
        model = next((m for m in provider["models"] if m["id"] == cfg.assistant_model), None)
        yield Check("assistant", "Dostawca i model", "ok" if model else "fail",
                    f"{provider['label']}, {model['label'] if model else cfg.assistant_model + ': nie ma takiego modelu'}",
                    "" if model else "dyktafon settings → Asystent")
    if provider["hooks"]:
        registered = False
        try:
            data = json.loads((Path.home() / ".claude.json").read_text(encoding="utf-8"))
            registered = any("dyktafon" in (p.get("mcpServers") or {}) for p in (data.get("projects") or {}).values())
        except (OSError, ValueError, AttributeError):
            pass
        ok = registered or _t3_server()
        yield Check("assistant", "Narzędzia asystenta (MCP)", "ok" if ok else "fail",
                    "" if ok else "Bez nich asystent nie mówi i nie widzi ekranu.", "" if ok else "./install.sh")
    else:
        ok = _t3_server()
        yield Check("assistant", "Narzędzia asystenta (MCP)", "ok" if ok else "warn",
                    "" if ok else f"{provider['label']} bierze je z T3 Code, a nie widzę ich tam.",
                    "" if ok else "INSTALL.md, krok „Inny dostawca niż Claude”")
        yield Check("assistant", "Przerywanie w pół kroku", "warn",
                    f"{provider['label']} nie ma haków Claude Code: „stop” i poprawki docierają dopiero przy następnym "
                    "narzędziu pulpitu, a polecenia powłoki nie pytają o zgodę.")


def _t3_server() -> bool:
    """Is the desktop's MCP server among the ones T3 Code gives its agents? (Which project it belongs to
    is not checked: the file knows projects by id only.)"""
    try:
        return "mcp_server.py" in (t3.home() / "userdata/settings.json").read_text(encoding="utf-8")
    except OSError:
        return False


def _service() -> Iterator[Check]:
    from .__main__ import send

    st = send({"cmd": "status"})
    yield Check("core", "Usługa działa", "ok" if st else "fail", (st or {}).get("headline", ""), "" if st else "systemctl --user restart dyktafon")
    for action, why in ((st or {}).get("shortcut_errors") or {}).items():
        yield Check("core", f"Skrót: {action}", "fail", why, "dyktafon settings → Dyktowanie: wybierz inny")


def run(cfg: config.Config | None = None) -> list[Check]:
    if cfg is None:
        cfg, err = config.load()
    else:
        err = None
    out = [Check("core", "Plik ustawień", "fail" if err and "nieznane" not in err else "warn", err)] if err else []
    steps: list[Callable[[], Iterator[Check]]] = [
        _session, _packages, _typing, lambda: _trigger(cfg), lambda: _whisper(cfg), _service,
        lambda: _voice(cfg), lambda: _assistant(cfg)]
    for step in steps:
        try:
            out += step()
        except Exception as ex:  # noqa: BLE001 - one broken check must not hide the others
            out.append(Check("extra", "Sprawdzenie nie wyszło", "warn", f"{type(ex).__name__}: {ex}"))
    return out


def main(as_json: bool) -> int:
    checks = run()
    if as_json:
        print(json.dumps([asdict(c) for c in checks], ensure_ascii=False, indent=2))
    else:
        for c in checks:
            print(f"{ {'ok': '✓', 'warn': '!', 'fail': '✗'}[c.state]} {c.title}{': ' + c.detail if c.detail else ''}")
            if c.fix:
                print(f"    → {c.fix}")
    return 1 if any(c.state == "fail" for c in checks) else 0
