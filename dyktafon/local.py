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

from .desk import DeskError
from .hands import Ambiguous, Hands, Refused
from .kwin import KWinError
from .a11y import ControlsError
from .quick import number, parse, plain, same_name
from .windows import find_apps

log = logging.getLogger("dyktafon.local")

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


def spoken_time(t: datetime, language: str = "pl") -> str:
    if language != "pl":
        return f"It is {t:%H:%M}."
    h = _HOURS[t.hour] if t.hour <= 20 else f"dwudziesta {_HOURS[t.hour - 20]}"
    return f"Jest {h}." if t.minute == 0 else f"Jest {h if t.hour else 'zero'} {'zero ' if t.minute < 10 else ''}{t.minute}."


def spoken_date(t: datetime, language: str = "pl") -> str:
    if language != "pl":
        return f"Today is {t:%A}, {t:%B} {t.day}."
    d = _ORDINALS[t.day - 1] if t.day <= 20 else ("dwudziesty " + _ORDINALS[t.day - 21] if t.day < 30 else
                                                  "trzydziesty" + (" pierwszy" if t.day == 31 else ""))
    return f"Dziś jest {_DAYS[t.weekday()]}, {d} {_MONTHS[t.month - 1]}."


def spoken_span(seconds: float, language: str = "pl") -> str:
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
        bare = re.sub(r"^(?:uruchom|wlacz|odpal|zrob|otworz|start|run) (?:zestaw |routine )?", "", p)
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
                return Done("Ekran jest zablokowany", "Ekran jest zablokowany.", ok=False)
            done = getattr(self, f"_{do}")(intent)
        except Ambiguous as ex:
            n = self.hands.show_numbers(ex.window, ex.controls)
            return Done("Które? Powiedz numer", f"Pasuje {n}. Powiedz numer.")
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
        return Done("Na sam dół" if n > 100 else "Na samą górę" if n < -100 else "W dół" if n > 0 else "W górę")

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
        w = {"id": "active", "title": "okno"} if query == "active" else self._named_window(query)
        if w is None or action == "close" and query != "active" and self._is_page(w, query):
            return None
        r = self.desk.window(w["id"], action, i.get("monitor"))
        now = r.get("window") or {}
        if action == "close" and now:
            return Done("Okno pyta o coś przed zamknięciem", "Okno pyta o coś przed zamknięciem.", ok=False)
        verb = {"close": "Zamknięte", "minimize": "Zminimalizowane", "maximize": "Zmaksymalizowane", "restore": "Przywrócone",
                "fullscreen": "Pełny ekran", "left_half": "Lewa połowa", "right_half": "Prawa połowa",
                "move": "Przeniesione", "focus": "Na wierzchu"}[action]
        name = now.get("title") or w["title"]
        return Done(f"{verb}: {name[:50]}", note=f"okno „{name[:60]}”: {action}" + (f" na {i['monitor']}" if i.get("monitor") else ""))

    def _tab(self, i: dict) -> Done | None:
        active = next((w for w in self.desk.windows.list() if w["active"]), None)
        if not active or not BROWSERS.search(f"{active['app']} {active['cls']}"):
            return None
        self._act({"action": "keys", "combo": i["combo"]})
        return Done({"ctrl+w": "Karta zamknięta", "ctrl+t": "Nowa karta", "ctrl+shift+t": "Karta przywrócona", "f5": "Odświeżam",
                     "ctrl+tab": "Następna karta", "ctrl+shift+tab": "Poprzednia karta", "alt+left": "Wstecz"}[i["combo"]])

    # ---- buttons -------------------------------------------------------------------------------

    def _click(self, i: dict) -> Done:
        c = self.hands.click_on(i["name"], role=i.get("kind"), by_user=True)
        return Done(f"Kliknięte: {c['name'][:60]}", note=f"kliknięto „{c['name'][:60]}”")

    def _numbers(self, i: dict) -> Done:
        self.hands.show_numbers()
        return Done("Powiedz numer")

    def _number(self, i: dict) -> Done:
        c = self.hands.click_number(i["n"])
        return Done(f"Kliknięte: {c['name'][:60]}", note=f"kliknięto „{c['name'][:60]}”")

    def _clear(self, i: dict) -> Done:
        self.hands.hide_numbers()
        self.desk.clear()
        return Done("Ekran czysty")

    # ---- applications and pages ------------------------------------------------------------------

    def _open(self, i: dict) -> Done | None:
        query, monitor = i["query"], i.get("monitor")
        if not i.get("page"):
            place = next(((n, u) for n, u in self.cfg.places.items() if same_name(query, n)), None)
            apps = [a for _, a in find_apps(query, self.cfg.language) if same_name(query, a.name)]
            if apps and not place:
                self.daemon.hud.show(f"Otwieram: {apps[0].name}")
                r = self.desk.open_app(apps[0].id, monitor)
                return Done(f"Otwarte: {r['app']}" if r.get("window") else f"{r['app']} się uruchamia", note=f"otwarto {r['app']}")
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
        return Done(f"Otwarte: {sure[0]['title'][:50] or host(sure[0])}", note=f"otwarto stronę {sure[0]['url'][:120]}")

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
        where = {"google": "https://www.google.com/search?q=", "youtube": "https://www.youtube.com/results?search_query="}
        self.desk.open_url(where[i["where"]] + quote_plus(i["query"]))
        return Done(f"Szukam: {i['query']}", note=f"wyszukano „{i['query']}” w {i['where']}")

    def _routine(self, i: dict) -> Done:
        failed = self.daemon.run_routine(i["name"])
        if failed:
            return Done(f"{i['name']}: nie wszystko się udało", f"Nie udało się: {'; '.join(failed)[:200]}", ok=False)
        return Done(f"{i['name']}: gotowe", note=f"uruchomiono zestaw „{i['name']}”")

    def _save_routine(self, i: dict) -> Done | None:
        name = i["name"][:1].upper() + i["name"][1:]
        r = self.daemon.desk_command({"cmd": "routine", "op": "save", "name": name, "from_windows": True})
        if not r["ok"]:
            return None
        return Done(f"Zapamiętane: {name}")

    def _remember(self, i: dict) -> Done | None:
        text = i["text"][:1].upper() + i["text"][1:]
        r = self.daemon.desk_command({"cmd": "remember", "text": text})
        return Done(f"Zapamiętane: {text[:80]}") if r["ok"] else None

    # ---- sound ------------------------------------------------------------------------------------

    def _volume(self, i: dict) -> Done:
        sink = "@DEFAULT_AUDIO_SINK@"
        if "mute" in i:
            if subprocess.run(["wpctl", "set-mute", sink, "1" if i["mute"] else "0"], check=False, timeout=3).returncode:
                return None
            return Done("Wyciszone" if i["mute"] else "Dźwięk włączony")
        level = f"{i['level']}%" if "level" in i else f"{abs(i['delta'])}%{'+' if i['delta'] > 0 else '-'}"
        if subprocess.run(["wpctl", "set-volume", "-l", "1.0", sink, level], check=False, timeout=3).returncode:
            return None
        out = subprocess.run(["wpctl", "get-volume", sink], capture_output=True, text=True, timeout=3).stdout
        m = re.search(r"([\d.]+)", out)
        return Done(f"Głośność {float(m.group(1)):.0%}" if m else "Głośność zmieniona")

    def _voice(self, i: dict) -> Done:
        if "volume" in i:
            self.daemon.set_tts_volume(round(min(1.0, max(0.1, self.cfg.tts_volume + i["volume"])), 2))
            return Done(f"Głos: {self.cfg.tts_volume:.0%}")
        self.daemon.set_tts_speed(round(min(3.0, max(0.75, self.cfg.tts_speed + i["speed"])), 2))
        return Done(f"Tempo głosu: {self.cfg.tts_speed:g}×", "Teraz mówię w takim tempie.")

    def _repeat(self, i: dict) -> Done:
        last = self.daemon.speaker.last_text
        return Done("Powtarzam", last) if last else Done("Nie mam czego powtórzyć", ok=False)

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
            return Done("Nic teraz nie gra", ok=False)
        call(target, path, player, want)
        if want == "Pause":
            self._paused = target
        return Done({"Pause": "Pauza", "Play": "Gram dalej", "Next": "Następny", "Previous": "Poprzedni"}[want])

    # ---- time and the rest ------------------------------------------------------------------------

    def _time(self, i: dict) -> Done:
        now = datetime.now()
        return Done(f"{now:%H:%M}", spoken_time(now, self.cfg.language))

    def _date(self, i: dict) -> Done:
        s = spoken_date(datetime.now(), self.cfg.language)
        return Done(s, s)

    def _remind(self, i: dict) -> Done:
        self.daemon.later.remind(time.time() + i["seconds"], i["text"])
        span = spoken_span(i["seconds"], self.cfg.language)
        return Done(f"Za {span}: {i['text'] or 'koniec czasu'}",
                    f"Dobrze, za {span}." if self.desk.locked() else "")

    def _lock(self, i: dict) -> Done:
        subprocess.run(["loginctl", "lock-session"], check=False, timeout=3)
        return Done("Blokuję ekran")
