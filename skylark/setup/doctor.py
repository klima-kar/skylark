"""Is everything here that dictation and the assistant need? ``skylark doctor`` and the settings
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

from skylark import paths
from skylark import config
from skylark.speech import gpu
from skylark.input import layout
from skylark.input import solaar as mouse
from skylark.assistant import t3
from skylark.i18n import tr

RPMS = ("python3-pyqt6", "python3-evdev", "python3-numpy", "python3-pillow", "python3-gobject", "at-spi2-core",
        "qt6-qtdeclarative", "layer-shell-qt", "pipewire-utils", "wl-clipboard", "libnotify")
# command, package: any build of these will do.
COMMANDS = (("uv", "uv"),)


# What a keyboard layout needs besides a–z to write a language.
LETTERS = {"pl": "ąćęłńóśźż", "de": "äöüß", "cs": "áčďéěíňóřšťúůýž", "es": "áéíñóúü¿¡", "fr": "àâçéèêëîïôùû", "it": "àèéìòù",
           "uk": "абвгґдеєжзиіїйклмнопрстуфхцчшщьюя"}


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
    yield Check("core", tr("KDE Plasma on Wayland"), "ok" if kde and wayland else "fail",
                "" if kde and wayland else tr("Windows, screenshots and overlays work only in KWin on Wayland."))


def missing_packages() -> list[str]:
    """The Fedora packages that are not installed; ``install.sh --system`` installs these."""
    missing = [p for p in RPMS if _run("rpm", "-q", "--whatprovides", p) is None]
    return missing + [pkg for cmd, pkg in COMMANDS if not shutil.which(cmd)]


def _packages() -> Iterator[Check]:
    if not shutil.which("rpm"):
        yield Check("core", tr("System packages"), "warn", tr("Not Fedora: check for the counterparts of {names} yourself.", names=', '.join(RPMS)))
        return
    missing = missing_packages()
    yield Check("core", tr("System packages"), "fail" if missing else "ok", tr("Missing: {names}", names=', '.join(missing)) if missing else "",
                "./install.sh --system" if missing else "")


def _typing(cfg: config.Config) -> Iterator[Check]:
    ok = os.access("/dev/uinput", os.W_OK)
    yield Check("core", tr("Typing and clicking (/dev/uinput)"), "ok" if ok else "fail",
                "" if ok else tr("Without access no text can be typed."),
                "" if ok else "./install.sh --system")
    name, variant = layout.current()
    missing = [c for c in LETTERS.get(cfg.user_language, "") if c not in (layout.keys(name, variant) or layout.keys("us"))]
    yield Check("core", tr("Keyboard layout"), "warn" if missing else "ok",
                tr("The layout “{layout}” has no {letters}: these come out without their accents, or not at all.", layout=name,
                   letters=" ".join(missing)) if missing else name,
                tr("System Settings → Keyboard → Layouts: add a layout of your language and put it first") if missing else "")


def _trigger(cfg: config.Config) -> Iterator[Check]:
    keys_ = [s for s in (cfg.shortcut_dictate, cfg.shortcut_new, cfg.shortcut_continue) if s]
    button = mouse.button()
    if not keys_ and not button:
        yield Check("core", tr("How to start talking"), "fail", tr("No shortcut is set."),
                    "skylark set shortcut_dictate 'Meta+Alt+Space'")
        return
    yield Check("core", tr("How to start talking"), "ok", " · ".join([*([f"{button} (Solaar)"] if button else []), *keys_]))
    if button and not mouse.running():
        yield Check("core", tr("Mouse button"), "warn", tr("Solaar is not running, so the button does nothing."), "solaar --window=hide")
    if button and cfg.assistant_enabled and not (cfg.shortcut_new and cfg.shortcut_continue):
        from evdev import ecodes, list_devices, InputDevice

        def is_keyboard(path: str) -> bool:
            try:
                dev = InputDevice(path)
            except OSError:
                return False
            with_ctrl = ecodes.KEY_LEFTCTRL in dev.capabilities().get(ecodes.EV_KEY, []) and not dev.name.startswith("skylark-")
            dev.close()
            return with_ctrl

        ok = any(is_keyboard(p) for p in list_devices())
        yield Check("assistant", tr("Ctrl and Shift with the mouse button"), "ok" if ok else "warn",
                    "" if ok else tr("The keyboard cannot be read, so the mouse button only dictates. Give the assistant shortcuts of its own, "
                                  "or allow reading the keyboard (every program of yours can then read the keys)."),
                    "" if ok else "skylark set shortcut_new 'Meta+Alt+N'; skylark set shortcut_continue 'Meta+Alt+M'")


def _whisper(cfg: config.Config) -> Iterator[Check]:
    python = Path(cfg.cpu_python).expanduser()
    ok = python.exists()
    yield Check("core", tr("Whisper on the processor"), "ok" if ok else "fail", "" if ok else tr("Missing: {names}", names=python), "" if ok else "./install.sh")
    have = cfg.model_path(cfg.cpu_model) is not None
    yield Check("core", tr("Model {name}", name=cfg.cpu_model), "ok" if have else "fail", "" if have else tr("It is not in {folder}", folder=cfg.models_dir),
                "" if have else f"skylark fetch whisper {cfg.cpu_model}")
    if cfg.mode == "cpu":
        return
    how = gpu.runtime(cfg.gpu_runtime)
    if how is None:
        yield Check("gpu", tr("Whisper on the graphics card"), "warn", tr("No AMD card with ROCm and no NVIDIA card: the processor does it (~4 s a sentence)."))
        return
    if how == "podman":
        ready = gpu.image_exists(cfg.image)
        what = tr("the image {image}", image=cfg.image)
    else:
        ready = gpu.cuda_env(python) is not None
        what = tr("the CUDA libraries")
    vram = gpu.vram_gb()
    size = f"{vram[1]:.0f} GB VRAM" if vram else ""
    yield Check("gpu", tr("Whisper on the graphics card"), "ok" if ready else "warn",
                size if ready else tr("There is a card ({card}), but it lacks {what}: the processor does it.", card=size or 'NVIDIA', what=what), "" if ready else "./install.sh --gpu")
    for name in dict.fromkeys([cfg.gpu_model, cfg.gpu_fallback_model]):
        if ready and name and cfg.model_path(name) is None:
            yield Check("gpu", tr("Model {name}", name=name), "warn", tr("Not downloaded."), f"skylark fetch whisper {name}")


def _voice(cfg: config.Config) -> Iterator[Check]:
    if not cfg.tts_enabled:
        return
    python = Path(cfg.tts_python).expanduser()
    if not python.exists():
        yield Check("assistant", tr("The assistant's voice"), "warn", tr("Piper is missing: the assistant will only write."), "./install.sh")
    elif not cfg.voice_path.exists():
        yield Check("assistant", tr("The assistant's voice"), "warn", tr("The voice {name} is missing.", name=cfg.voice_path.stem), f"skylark fetch voice {cfg.voice_path.stem}")
    else:
        yield Check("assistant", tr("The assistant's voice"), "ok", cfg.voice_path.stem)


def _assistant(cfg: config.Config) -> Iterator[Check]:
    if not cfg.assistant_enabled:
        return
    cmd = t3.cli(cfg)
    if not cmd:
        yield Check("assistant", "T3 Code", "warn", tr("No t3 command: dictation works, the assistant does not."),
                    tr("Install T3 Code (https://t3.codes), sign a provider in and run ./install.sh"))
        return
    project = Path(cfg.assistant_project).expanduser()
    if not (project / "CLAUDE.md").exists():
        yield Check("assistant", tr("The assistant's project"), "fail", tr("{folder} is not the assistant/ folder of this repo.", folder=project),
                    f"skylark set assistant_project {paths.REPOSITORY / 'asystent'}")
    else:
        known = _run(cmd, "thread", "list", "--json", "--project", str(project), timeout=20)
        yield Check("assistant", tr("The assistant's project in T3 Code"), "ok" if known is not None else "warn",
                    str(project) if known is not None else tr("T3 Code is not running or does not know the project."),
                    "" if known is not None else tr("Start T3 Code, then: {command}", command=f"{cmd} project add --title '{tr('Voice assistant')}' {project}"))
    found = t3.providers()
    provider = next((p for p in found if p["id"] == cfg.assistant_provider), None)
    if not found:
        yield Check("assistant", tr("Provider and model"), "warn", tr("T3 Code's list cannot be read; the names entered go out unchecked."))
        provider = {"label": cfg.assistant_provider, "hooks": cfg.assistant_provider in t3.HOOKED}
    elif provider is None or not provider["ready"]:
        yield Check("assistant", tr("Provider"), "fail", tr("{provider} is switched off or not signed in in T3 Code. Ready: {names}.", provider=cfg.assistant_provider,
                    names=", ".join(p["id"] for p in found if p["ready"]) or tr("none")),
                    tr("skylark settings → Assistant, or sign it in in T3 Code (Settings → Providers)"))
        return
    else:
        model = next((m for m in provider["models"] if m["id"] == cfg.assistant_model), None)
        yield Check("assistant", tr("Provider and model"), "ok" if model else "fail",
                    f"{provider['label']}, {model['label'] if model else tr('{model}: there is no such model', model=cfg.assistant_model)}",
                    "" if model else tr("skylark settings → Assistant"))
    if provider["hooks"]:
        registered = False
        try:
            data = json.loads((Path.home() / ".claude.json").read_text(encoding="utf-8"))
            registered = any("skylark" in (p.get("mcpServers") or {}) for p in (data.get("projects") or {}).values())
        except (OSError, ValueError, AttributeError):
            pass
        ok = registered or _t3_server()
        yield Check("assistant", tr("The assistant's tools (MCP)"), "ok" if ok else "fail",
                    "" if ok else tr("Without them the assistant cannot speak or see the screen."), "" if ok else "./install.sh")
    else:
        ok = _t3_server()
        yield Check("assistant", tr("The assistant's tools (MCP)"), "ok" if ok else "warn",
                    "" if ok else tr("{provider} takes them from T3 Code, and they are not there.", provider=provider['label']),
                    "" if ok else tr("INSTALL.md, step 3 (a provider other than Claude)"))
        yield Check("assistant", tr("Stopping halfway"), "warn",
                    tr("{provider} has no Claude Code hooks: “stop” and corrections arrive only with its next desktop tool, "
                       "and shell commands do not ask first.", provider=provider["label"]))


def _t3_server() -> bool:
    """Is the desktop's MCP server among the ones T3 Code gives its agents? (Which project it belongs to
    is not checked: the file knows projects by id only.)"""
    try:
        return "mcp_server.py" in (t3.home() / "userdata/settings.json").read_text(encoding="utf-8")
    except OSError:
        return False


def _service() -> Iterator[Check]:
    from skylark.client import send
    from skylark.input.shortcuts import ACTIONS

    st = send({"cmd": "status"})
    yield Check("core", tr("The service is running"), "ok" if st else "fail", (st or {}).get("headline", ""), "" if st else "systemctl --user restart skylark")
    for action, why in ((st or {}).get("shortcut_errors") or {}).items():
        yield Check("core", tr("Shortcut: {name}", name=tr(ACTIONS.get(action, action))), "fail", why, tr("skylark settings → Dictation: pick another"))


def run(cfg: config.Config | None = None) -> list[Check]:
    if cfg is None:
        cfg, err = config.load()
    else:
        err = None
    out = [Check("core", tr("Settings file"), "fail" if not isinstance(err, config.Unknown) else "warn", err)] if err else []
    steps: list[Callable[[], Iterator[Check]]] = [
        _session, _packages, lambda: _typing(cfg), lambda: _trigger(cfg), lambda: _whisper(cfg), _service,
        lambda: _voice(cfg), lambda: _assistant(cfg)]
    for step in steps:
        try:
            out += step()
        except Exception as ex:  # noqa: BLE001 - one broken check must not hide the others
            out.append(Check("extra", tr("A check failed"), "warn", f"{type(ex).__name__}: {ex}"))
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
