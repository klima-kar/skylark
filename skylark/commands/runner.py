"""Carries out the simple commands quick.py understood, at once and without a model.

``Local.run`` returns a ``Done`` or None. None = not surely what was meant (no such window, two
applications with that name): the command then goes to the assistant as usual.
"""

from __future__ import annotations

import logging
import re
import subprocess
import threading
import time
from dataclasses import dataclass
from datetime import datetime
from urllib.parse import quote_plus, urlsplit

from PyQt6.QtDBus import QDBusConnection, QDBusMessage

from skylark import config
from skylark.desktop.desk import DeskError
from skylark.desktop.hands import Ambiguous, Hands, Refused
from skylark.i18n import tr
from skylark.desktop.kwin import KWinError
from skylark.desktop.accessibility import ControlsError
from skylark.commands.parser import number, parse, plain, same_name
from skylark.desktop.windows import find_apps

log = logging.getLogger("skylark.local")

BROWSERS = re.compile(r"firefox|chrome|chromium|brave|vivaldi|edge|librewolf|zen|opera", re.I)
AGAIN = {"scroll", "volume", "tab", "media", "voice"}
NEEDS_SCREEN = {"scroll", "window", "tab", "numbers", "number", "click", "open", "show", "search", "routine"}

_HOURS = ("północ pierwsza druga trzecia czwarta piąta szósta siódma ósma dziewiąta dziesiąta jedenasta dwunasta trzynasta "
          "czternasta piętnasta szesnasta siedemnasta osiemnasta dziewiętnasta dwudziesta").split()
_ORDINALS = ("pierwszy drugi trzeci czwarty piąty szósty siódmy ósmy dziewiąty dziesiąty jedenasty dwunasty trzynasty "
             "czternasty piętnasty szesnasty siedemnasty osiemnasty dziewiętnasty dwudziesty").split()
_MONTHS = ("stycznia lutego marca kwietnia maja czerwca lipca sierpnia września października listopada grudnia").split()
_DAYS = "poniedziałek wtorek środa czwartek piątek sobota niedziela".split()


@dataclass
class Done:
    show: str  # for the status pill
    say: str = ""  # aloud: only when the answer is not visible by itself
    ok: bool = True
    note: str = ""  # for the assistant's next turn: what the user had done meanwhile


def spoken_time(t: datetime, language: str = "en") -> str:
    if language != "pl":
        return f"It is {t:%H:%M}."
    h = _HOURS[t.hour] if t.hour <= 20 else f"dwudziesta {_HOURS[t.hour - 20]}"
    return f"Jest {h}." if t.minute == 0 else f"Jest {h if t.hour else 'zero'} {'zero ' if t.minute < 10 else ''}{t.minute}."


def spoken_date(t: datetime, language: str = "en") -> str:
    if language != "pl":
        return f"Today is {t:%A}, {t:%B} {t.day}."
    d = _ORDINALS[t.day - 1] if t.day <= 20 else ("dwudziesty " + _ORDINALS[t.day - 21] if t.day < 30 else
                                                  "trzydziesty" + (" pierwszy" if t.day == 31 else ""))
    return f"Dziś jest {_DAYS[t.weekday()]}, {d} {_MONTHS[t.month - 1]}."


def spoken_span(seconds: float, language: str = "en") -> str:
    """"5 minut", "2 godziny", "1 minutę": after "za"."""
    s = round(seconds)
    n, forms = (s // 3600, ("godzinę", "godziny", "godzin")) if s >= 3600 and s % 3600 == 0 else (
        (round(s / 60), ("minutę", "minuty", "minut")) if s >= 60 else (s, ("sekundę", "sekundy", "sekund")))
    if language != "pl":
        return f"{n} " + {"g": "hour", "m": "minute", "s": "second"}[forms[0][0]] + ("" if n == 1 else "s")
    form = forms[0] if n == 1 else forms[1] if n % 10 in (2, 3, 4) and n % 100 not in (12, 13, 14) else forms[2]
    return form if n == 1 else f"{n} {form}"


class Local:
    def __init__(self, desk, hands: Hands, cfg, daemon) -> None:
        self.desk, self.hands, self.cfg, self.daemon = desk, hands, cfg, daemon
        self._last: tuple[float, dict] | None = None
        self._paused = ""  # the player paused last

    def understand(self, text: str) -> dict | None:
        """The command in ``text``, with what only this moment tells: routines, numbers on the screen."""
        p = plain(text)
        bare = re.sub(r"^(?:uruchom|wlacz|odpal|zrob|otworz|start|run|do|open|launch) (?:the |my )?(?:zestaw |routine )?", "", p)
        for name in self.daemon.routines.all():
            if plain(name) in (p, bare):
                return {"do": "routine", "name": name}
        if self.hands.numbers_shown and (n := number(p)) is not None:
            return {"do": "number", "n": n}
        intent = parse(text)
        if intent and intent["do"] == "again":
            if not self._last or time.monotonic() - self._last[0] > 90:
                return None
            return self._last[1]
        return intent

    def run(self, intent: dict) -> Done | None:
        do = intent["do"]
        try:
            if do in NEEDS_SCREEN and self.desk.locked():
                return Done(tr("The screen is locked"), tr("The screen is locked."), ok=False)
            done = getattr(self, f"_{do}")(intent)
        except Ambiguous as ex:
            n = self.hands.show_numbers(ex.window, ex.controls)
            return Done(tr("Which one? Say its number"), tr("{n} match. Say the number.", n=n))
        except (Refused, ControlsError, DeskError, KWinError, OSError) as ex:
            log.info("%s: %s", intent, ex)
            return None
        if done and do in AGAIN:
            self._last = (time.monotonic(), intent)
        return done

    # ---- pointer, windows, tabs ----------------------------------------------------------------

    def _act(self, *steps: dict) -> None:
        r = self.hands.act(list(steps), by_user=True)
        if not r["ok"]:
            raise Refused(r["error"])

    def _scroll(self, i: dict) -> Done:
        at = self.desk.cursor()
        if not at.get("monitor"):
            m = self.desk.current_monitor()
            at = {"monitor": m.alias, "x": m.w * m.scale / 2, "y": m.h * m.scale / 2}
        n = i["amount"]
        self._act({"action": "scroll", "monitor": at["monitor"], "x": at["x"], "y": at["y"], "amount": n})
        return Done(tr("To the bottom") if n > 100 else tr("To the top") if n < -100 else tr("Down") if n > 0 else tr("Up"))

    def _named_window(self, query: str) -> dict | None:
        """The one application meant; None when no window surely has that name."""
        wins = self.desk.windows.list()
        hits = [w for w in wins if same_name(query, f"{w['app']} {w['cls']}")] or [
            w for w in wins if same_name(query, w["title"])]
        return hits[0] if len({w["app"] for w in hits}) == 1 else None

    def _is_page(self, w: dict, query: str) -> bool:
        """A page named by its title: closing the window would close every other tab too."""
        return bool(BROWSERS.search(w["app"])) and not same_name(query, f"{w['app']} {w['cls']}")

    def _window(self, i: dict) -> Done | None:
        query, action = i["query"], i["action"]
        w = {"id": "active", "title": tr("window")} if query == "active" else self._named_window(query)
        if w is None or action == "close" and query != "active" and self._is_page(w, query):
            return None
        r = self.desk.window(w["id"], action, i.get("monitor"))
        now = r.get("window") or {}
        if action == "close" and now:
            return Done(tr("The window asks something before it closes"), tr("The window asks something before it closes."), ok=False)
        verb = {"close": tr("Closed"), "minimize": tr("Minimized"), "maximize": tr("Maximized"), "restore": tr("Restored"),
                "fullscreen": tr("Full screen"), "left_half": tr("Left half"), "right_half": tr("Right half"),
                "move": tr("Moved"), "focus": tr("In front")}[action]
        name = now.get("title") or w["title"]
        return Done(f"{verb}: {name[:50]}", note=f"window “{name[:60]}”: {action}" + (f" to {i['monitor']}" if i.get("monitor") else ""))

    def _tab(self, i: dict) -> Done | None:
        active = next((w for w in self.desk.windows.list() if w["active"]), None)
        if not active or not BROWSERS.search(f"{active['app']} {active['cls']}"):
            return None
        self._act({"action": "keys", "combo": i["combo"]})
        return Done({"ctrl+w": tr("Tab closed"), "ctrl+t": tr("New tab"), "ctrl+shift+t": tr("Tab reopened"), "f5": tr("Reloading"),
                     "ctrl+tab": tr("Next tab"), "ctrl+shift+tab": tr("Previous tab"), "alt+left": tr("Back")}[i["combo"]])

    # ---- buttons -------------------------------------------------------------------------------

    def _click(self, i: dict) -> Done:
        c = self.hands.click_on(i["name"], role=i.get("kind"), by_user=True)
        return Done(tr("Clicked: {name}", name=c['name'][:60]), note=f"clicked “{c['name'][:60]}”")

    def _numbers(self, i: dict) -> Done:
        self.hands.show_numbers()
        return Done(tr("Say a number"))

    def _number(self, i: dict) -> Done:
        c = self.hands.click_number(i["n"])
        return Done(tr("Clicked: {name}", name=c['name'][:60]), note=f"clicked “{c['name'][:60]}”")

    def _clear(self, i: dict) -> Done:
        self.hands.hide_numbers()
        self.desk.clear()
        return Done(tr("Screen cleared"))

    # ---- applications and pages ------------------------------------------------------------------

    def _open(self, i: dict) -> Done | None:
        query, monitor = i["query"], i.get("monitor")
        if not i.get("page"):
            place = next(((n, u) for n, u in self.cfg.places.items() if same_name(query, n)), None)
            apps = [a for _, a in find_apps(query, self.cfg.user_language, self.cfg.ui) if same_name(query, a.name)]
            if apps and not place:
                self.daemon.hud.show(tr("Opening: {name}", name=apps[0].name))
                r = self.desk.open_app(apps[0].id, monitor)
                return Done(tr("Opened: {name}", name=r['app']) if r.get("window") else tr("{name} is starting", name=r['app']), note=f"opened {r['app']}")
        pages = self.desk.pages.find(query, self.cfg.places, self.cfg.browser_history, 5)
        host = lambda p: (urlsplit(p["url"]).hostname or "").removeprefix("www.")  # noqa: E731
        sure = [p for p in pages if p["score"] >= 0.85 and (
            same_name(query, p["title"]) or same_name(query, host(p).replace(".", " ")))]
        if not sure or len({host(p) for p in sure}) > 1 and sure[0]["score"] - next(
                p["score"] for p in sure if host(p) != host(sure[0])) < 0.05:
            return None
        self.desk.open_url(sure[0]["url"])
        if monitor:
            threading.Thread(target=self._browser_to, args=(monitor,), daemon=True).start()
        return Done(tr("Opened: {name}", name=sure[0]['title'][:50] or host(sure[0])), note=f"opened the page {sure[0]['url'][:120]}")

    def _browser_to(self, monitor: str) -> None:
        time.sleep(0.6)
        try:
            w = next((w for w in self.desk.windows.list() if BROWSERS.search(w["app"])), None)
            if w:
                self.desk.window(w["id"], "move", monitor)
        except (DeskError, KWinError) as ex:
            log.info("browser to %s: %s", monitor, ex)

    def _show(self, i: dict) -> Done | None:
        w = self._named_window(i["query"])
        if w is None:
            return self._open({**i, "page": False})
        return self._window({"query": i["query"], "action": "move" if i.get("monitor") else "focus", "monitor": i.get("monitor")})

    def _search(self, i: dict) -> Done:
        engine = config.SEARCH_ENGINES.get(self.cfg.search_engine, self.cfg.search_engine)  # or an address of the user's own
        where = "https://www.youtube.com/results?search_query=" if i["where"] == "youtube" else engine
        self.desk.open_url(where + quote_plus(i["query"]))
        return Done(tr("Searching: {text}", text=i['query']), note=f"searched {i['where']} for “{i['query']}”")

    def _routine(self, i: dict) -> Done:
        failed = self.daemon.run_routine(i["name"])
        if failed:
            return Done(tr("{name}: not everything worked", name=i['name']), tr("This failed: {what}", what='; '.join(failed)[:200]), ok=False)
        return Done(tr("{name}: done", name=i['name']), note=f"ran the routine “{i['name']}”")

    def _save_routine(self, i: dict) -> Done | None:
        name = i["name"][:1].upper() + i["name"][1:]
        r = self.daemon.desk_command({"cmd": "routine", "op": "save", "name": name, "from_windows": True})
        if not r["ok"]:
            return None
        return Done(tr("Remembered: {text}", text=name))

    def _remember(self, i: dict) -> Done | None:
        text = i["text"][:1].upper() + i["text"][1:]
        r = self.daemon.desk_command({"cmd": "remember", "text": text})
        return Done(tr("Remembered: {text}", text=text[:80])) if r["ok"] else None

    # ---- sound ------------------------------------------------------------------------------------

    def _volume(self, i: dict) -> Done:
        sink = "@DEFAULT_AUDIO_SINK@"
        if "mute" in i:
            if subprocess.run(["wpctl", "set-mute", sink, "1" if i["mute"] else "0"], check=False, timeout=3).returncode:
                return None
            return Done(tr("Muted") if i["mute"] else tr("Sound on"))
        level = f"{i['level']}%" if "level" in i else f"{abs(i['delta'])}%{'+' if i['delta'] > 0 else '-'}"
        if subprocess.run(["wpctl", "set-volume", "-l", "1.0", sink, level], check=False, timeout=3).returncode:
            return None
        out = subprocess.run(["wpctl", "get-volume", sink], capture_output=True, text=True, timeout=3).stdout
        m = re.search(r"([\d.]+)", out)
        return Done(tr("Volume {level:.0%}", level=float(m.group(1))) if m else tr("Volume changed"))

    def _voice(self, i: dict) -> Done:
        if "volume" in i:
            self.daemon.set_tts_volume(round(min(1.0, max(0.1, self.cfg.tts_volume + i["volume"])), 2))
            return Done(tr("Voice: {level:.0%}", level=self.cfg.tts_volume))
        self.daemon.set_tts_speed(round(min(3.0, max(0.75, self.cfg.tts_speed + i["speed"])), 2))
        return Done(tr("Voice speed: {speed:g}×", speed=self.cfg.tts_speed), tr("I speak at this speed now."))

    def _repeat(self, i: dict) -> Done:
        last = self.daemon.speaker.last_text
        return Done(tr("Again"), last) if last else Done(tr("There is nothing to repeat"), ok=False)

    def _media(self, i: dict) -> Done | None:
        bus = QDBusConnection.sessionBus()

        def call(service: str, path: str, iface: str, method: str, *args):
            msg = QDBusMessage.createMethodCall(service, path, iface, method)
            msg.setArguments(list(args))
            return bus.call(msg, timeout=1000).arguments()

        names = (call("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", "ListNames") or [[]])[0]
        path, player = "/org/mpris/MediaPlayer2", "org.mpris.MediaPlayer2.Player"
        # playerctld and Plasma's bridge repeat other players
        found = [n for n in names if n.startswith("org.mpris.MediaPlayer2.") and "playerctld" not in n]
        found.sort(key=lambda n: (n != self._paused, "kdeconnect" in n))  # the one paused here first, the phone last
        state = {n: (call(n, path, "org.freedesktop.DBus.Properties", "Get", player, "PlaybackStatus") or [""])[0] for n in found}
        want = i["what"]
        order = ["Paused", "Playing", "Stopped"] if want == "Play" else ["Playing", "Paused"]
        target = next((n for s in order for n in found if state[n] == s), None)
        if target is None:
            return Done(tr("Nothing is playing"), ok=False)
        call(target, path, player, want)
        if want == "Pause":
            self._paused = target
        return Done({"Pause": tr("Paused"), "Play": tr("Playing"), "Next": tr("Next"), "Previous": tr("Previous")}[want])

    # ---- time and the rest ------------------------------------------------------------------------

    def _time(self, i: dict) -> Done:
        now = datetime.now()
        return Done(f"{now:%H:%M}", spoken_time(now, self.cfg.voice_language))

    def _date(self, i: dict) -> Done:
        now = datetime.now()
        return Done(spoken_date(now, self.cfg.ui), spoken_date(now, self.cfg.voice_language))

    def _remind(self, i: dict) -> Done:
        self.daemon.later.remind(time.time() + i["seconds"], i["text"])
        return Done(tr("In {span}: {text}", span=spoken_span(i["seconds"], self.cfg.ui), text=i["text"] or tr("time is up")),
                    tr("All right, in {span}.", span=spoken_span(i["seconds"], self.cfg.voice_language)) if self.desk.locked() else "")

    def _lock(self, i: dict) -> Done:
        subprocess.run(["loginctl", "lock-session"], check=False, timeout=3)
        return Done(tr("Locking the screen"))
