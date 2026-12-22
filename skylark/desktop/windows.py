"""Windows and applications on KDE Plasma: list, bring to the front, move, resize, close, launch."""

from __future__ import annotations

import json
import logging
import os
import shutil
import subprocess
import time
from configparser import ConfigParser, Error as IniError
from dataclasses import dataclass
from pathlib import Path

from skylark.desktop.kwin import KWin
from skylark.matching import fold, score

log = logging.getLogger("skylark.windows")

ACTIONS = ("focus", "move", "maximize", "restore", "minimize", "fullscreen", "left_half", "right_half", "close")

_LIST = """
return workspace.stackingOrder.filter(function (w) {
  return !w.deleted && (w.normalWindow && !w.skipTaskbar || w.dialog);
}).reverse().map(function (w) {
  var g = w.frameGeometry, b = w.bufferGeometry;  // b: with the shadow margin, where the surface starts
  return {id: String(w.internalId), app: w.desktopFileName || w.resourceClass, cls: w.resourceClass,
          pid: w.pid, bx: b.x, by: b.y,
          title: w.caption, screen: w.output ? w.output.name : "", x: g.x, y: g.y, w: g.width, h: g.height,
          active: w.active, minimized: w.minimized, maximized: w.maximizeMode === 3, fullscreen: w.fullScreen};
});
"""
_ACT = """
var id = %(id)s, action = %(action)s, screen = %(screen)s;
var w = workspace.windowList().filter(function (c) { return String(c.internalId) === id; })[0];
if (!w) throw "the window is gone";
if (action === "close") { w.closeWindow(); return true; }
if (action === "minimize") { w.minimized = true; return true; }
w.minimized = false;
var half = action === "left_half" || action === "right_half";
if (w.fullScreen && (screen || half || action === "restore")) w.fullScreen = false;
if (screen && w.output.name !== screen) {
  var s = workspace.screens.filter(function (o) { return o.name === screen; })[0];
  if (!s) throw "there is no monitor " + screen;
  workspace.sendClientToScreen(w, s);
}
if (action === "restore" || half) w.setMaximize(false, false);
if (action === "maximize") w.setMaximize(true, true);
if (action === "fullscreen") w.fullScreen = true;
if (half) {
  var a = workspace.clientArea(KWin.MaximizeArea, w), hw = Math.floor(a.width / 2);
  w.frameGeometry = {x: action === "left_half" ? a.x : a.x + a.width - hw, y: a.y, width: hw, height: a.height};
}
workspace.activeWindow = w;
workspace.raiseWindow(w);
return true;
"""


@dataclass
class App:
    id: str  # the .desktop file's name without the suffix
    name: str
    search: str  # names and keywords, for matching
    wm_class: str


def _app_dirs() -> list[Path]:
    home = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local/share"))
    system = os.environ.get("XDG_DATA_DIRS", "/usr/local/share:/usr/share").split(":")
    extra = [str(home / "flatpak/exports/share"), "/var/lib/flatpak/exports/share"]
    return [Path(d) / "applications" for d in dict.fromkeys([str(home), *system, *extra]) if d]


def apps(*languages: str) -> list[App]:
    """Installed applications (their .desktop files), the user's own ones first. Each is known by its names in
    English and in ``languages``; the last of these is the one shown."""
    found: dict[str, App] = {}
    hidden: set[str] = set()
    for folder in _app_dirs():
        for path in sorted(folder.glob("**/*.desktop")):
            app_id = "-".join(path.relative_to(folder).parts).removesuffix(".desktop")
            if app_id in found or app_id in hidden:
                continue
            ini = ConfigParser(interpolation=None, strict=False)
            try:
                ini.read_string(path.read_text(encoding="utf-8", errors="replace"))
                e = ini["Desktop Entry"]
            except (OSError, IniError, KeyError):
                continue
            if e.get("Type") != "Application" or "true" in (e.get("NoDisplay", "").lower(), e.get("Hidden", "").lower()):
                hidden.add(app_id)
                continue
            def said(key: str, entry=e) -> list[str]:
                return list(dict.fromkeys(v for v in (entry.get(key), *(entry.get(f"{key}[{x}]") for x in languages)) if v))

            name = next((e[k] for x in reversed(languages) if (k := f"Name[{x}]") in e), e.get("Name", app_id))
            found[app_id] = App(app_id, name, " ".join(said("Name") or [app_id]) + "\n" + " ".join(
                said("GenericName") + said("Keywords")), e.get("StartupWMClass", ""))
    return list(found.values())


def find_apps(query: str, *languages: str) -> list[tuple[float, App]]:
    out = []
    for a in apps(*languages):
        name, _, extra = a.search.partition("\n")
        s = max(score(query, name), 0.95 * score(query, a.id), 0.7 * score(query, extra))
        if s >= 0.6:
            # "Steam" before "Steam (native)": of equal matches the shortest name.
            out.append((s - 0.002 * min(len(a.name), 50), a))
    return sorted(out, key=lambda t: -t[0])


class Windows:
    def __init__(self, kwin: KWin) -> None:
        self.kwin = kwin

    def list(self) -> list[dict]:
        """Open windows, the topmost first."""
        return self.kwin.run(_LIST)

    def find(self, query: str) -> list[dict]:
        """Windows that answer ``query`` (an id, an application or a title), best first."""
        ranked = []
        for i, w in enumerate(self.list()):
            if query == w["id"]:
                return [w]
            s = max(score(query, f"{w['app']} {w['cls']}"), 0.9 * score(query, w["title"]))
            if s >= 0.6:
                ranked.append((-s, i, w))
        return [w for _, _, w in sorted(ranked, key=lambda r: r[:2])]

    def act(self, window_id: str, action: str, screen: str | None = None) -> dict | None:
        """Do it and return the window as it is afterwards (None when it is gone)."""
        now = self._act(window_id, action, screen)
        # WHY: a window leaving full screen first goes back to where it was, on its old monitor.
        if now and screen and now["screen"] != screen:
            now = self._act(window_id, action, screen)
        return now

    def _act(self, window_id: str, action: str, screen: str | None) -> dict | None:
        self.kwin.run(_ACT % {"id": json.dumps(window_id), "action": json.dumps(action), "screen": json.dumps(screen)})
        # WHY: the application answers a new size or a request to close when it gets to it.
        now, end = None, time.monotonic() + (1.5 if action == "close" else 0.6)
        while time.monotonic() < end:
            time.sleep(0.1)
            before, now = now, next((w for w in self.list() if w["id"] == window_id), None)
            if now is None or (now == before and action != "close"):
                break
        return now

    def of_app(self, names: tuple[str, ...]) -> list[dict]:
        want = {fold(n) for n in names if n}
        return [w for w in self.list() if fold(w["app"]) in want or fold(w["cls"]) in want]

    def raise_app(self, names: tuple[str, ...]) -> None:
        """Bring the application's topmost window to the front, if it has one."""
        for w in self.of_app(names)[:1]:
            if not w["active"]:
                self.kwin.run(_ACT % {"id": json.dumps(w["id"]), "action": '"focus"', "screen": "null"})

    def launch(self, app: App, wait: float) -> dict | None:
        """Start ``app`` and wait for its window. None = started, no window yet."""
        before = {w["id"] for w in self.list()}
        if shutil.which("kstart"):  # starts it in its own systemd scope, like the application menu
            cmd = ["kstart", "--application", app.id]
        else:
            cmd = ["systemd-run", "--user", "--collect", "--quiet", "--slice=app.slice", "--", "gtk-launch", app.id]
        subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        log.info("launch: %s", app.id)
        end = time.monotonic() + wait
        while time.monotonic() < end:
            time.sleep(0.25)
            mine = [w for w in self.of_app((app.id, app.wm_class)) if w["id"] not in before]
            if mine:
                return mine[0]
        new = [w for w in self.list() if w["id"] not in before]
        return new[0] if len(new) == 1 else None
