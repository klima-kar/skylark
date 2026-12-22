"""Mouse and keyboard for the assistant and for spoken commands: steps, controls by name, and the
checks on the way.

- Every step first looks whether the user has said stop, is speaking, or has taken the mouse.
- Before something that cannot be undone (gate.py) the daemon itself asks the user. The assistant's
  own ``confirm`` that got a yes covers one such action in the next minute.
- What the user names out loud themselves ("kliknij Wyślij") is their decision and is not asked again.
"""

from __future__ import annotations

import logging
import threading
import time

from skylark.desktop import safety as gate
from skylark.desktop.accessibility import Controls, ControlsError
from skylark.desktop.desk import Desk, DeskError
from skylark.i18n import tr
from skylark.matching import score, words

log = logging.getLogger("skylark.hands")

CLICKS = ("click", "double_click", "right_click", "middle_click")
GRANT_S = 60  # how long a yes the assistant got covers its next risky action
NUMBERS_S = 60  # how long the numbers on the screen are good for
TAKEOVER = 200  # logical pixels: a nudge is not a takeover


class Refused(Exception):
    """The step was not done; the text says why, for the model."""


def name_score(query: str, name: str) -> float:
    """1 = exactly this name; a name that says much more than was asked scores less."""
    q, n = words(query), words(name)
    if not q or not n:
        return 0.0
    if q == n:
        return 1.0
    s = score(query, name)
    return 0.0 if s < 0.6 else 0.95 * s * (0.7 + 0.3 * min(1.0, len(q) / len(n)))


class Hands:
    def __init__(self, desk: Desk, typer, controls: Controls, cfg, busy=lambda: None, said=lambda: "") -> None:
        """``busy()`` returns why the assistant may not touch anything now, or None; ``said()`` the
        words of the command it is working on."""
        self.said = said
        self.desk, self.typer, self.controls, self.cfg, self.busy = desk, typer, controls, cfg, busy
        self._stops = 0
        self._granted = -GRANT_S
        self._typed = ""  # since the last Enter: what a terminal would run
        self._numbers: tuple[float, dict, list[dict]] | None = None
        self._lock = threading.Lock()  # one batch at a time

    def stop(self) -> None:
        """End the batch that is running now."""
        self._stops += 1

    def grant(self) -> None:
        """The user has just said yes to the assistant's own question."""
        self._granted = time.monotonic()

    def use_grant(self) -> bool:
        """That yes, once."""
        ok = time.monotonic() - self._granted < GRANT_S
        self._granted = -GRANT_S
        return ok

    # ---- steps ------------------------------------------------------------------------------

    def act(self, steps: list[dict], by_user: bool = False) -> dict:
        """Do the steps in order; stops at the first that fails and says how many were done."""
        stops, done, notes = self._stops, 0, []
        mouse: tuple[int, int] | None = None  # where the last step left it
        with self._lock:
            for step in steps:
                try:
                    if self._stops != stops:
                        raise Refused("the user said stop: interrupted, do nothing more")
                    if not by_user and (why := self.busy()):
                        raise Refused(why)
                    if mouse and step.get("action") not in ("wait", "open_url"):
                        now = self.desk.cursor_global()
                        if now and max(abs(now[0] - mouse[0]), abs(now[1] - mouse[1])) > TAKEOVER:
                            raise Refused("the user has taken the mouse: interrupted. Look at the screen before you do anything else, "
                                          "and if it is not clear what they want, ask")
                    note = self._step(step, by_user, stops)
                    if note:
                        notes.append(note)
                except (Refused, ControlsError, DeskError) as ex:
                    log.info("step %d %s: %s", done + 1, step.get("action"), ex)
                    return {"ok": False, "done": done, "error": str(ex)}
                mouse = self.desk.cursor_global() if step.get("action") in (*CLICKS, "move", "scroll", "click_on") else (
                    mouse if step.get("action") in ("type", "keys") else None)
                done += 1
        return {"ok": True, "done": done, **({"notes": notes} if notes else {})}

    def _step(self, step: dict, by_user: bool, stops: int) -> str | None:
        act = str(step.get("action") or "")
        if act in (*CLICKS, "move", "scroll"):
            if act in ("click", "double_click", "middle_click") and not by_user:
                self._check_point(step)
            self._done(self.desk.pointer(act, step.get("monitor"), step.get("x"), step.get("y"), int(step.get("amount") or 3)))
        elif act == "click_on":
            c = self.click_on(str(step.get("name") or ""), step.get("window"), step.get("role"), step.get("nth"),
                              str(step.get("button") or "click"), by_user)
            return f"clicked {c['role']} “{c['name']}”"
        elif act == "type":
            text = str(step.get("text") or "")
            if not self.typer.type(text, self.cfg.type_delay_ms):
                raise Refused(tr("typing was interrupted") if self._stops != stops else tr("the text could not be typed"))
            self._typed += text
            if step.get("press_enter"):
                self._keys("enter", by_user)
        elif act == "keys":
            self._keys(str(step.get("combo") or ""), by_user)
        elif act == "open_url":
            self._done(self.desk.open_url(str(step.get("url") or "")))
        elif act == "wait":
            end = time.monotonic() + min(max(float(step.get("seconds", 0.2)), 0.0), 10.0)
            while (left := end - time.monotonic()) > 0 and self._stops == stops:
                time.sleep(min(left, 0.1))
        else:
            raise Refused(f"unknown step: {act!r}")
        return None

    @staticmethod
    def _done(reply: dict) -> None:
        if not reply.get("ok"):
            raise Refused(str(reply.get("error")))

    def _keys(self, combo: str, by_user: bool) -> None:
        c = combo.lower().replace(" ", "")
        enter = c.split("+")[-1] in ("enter", "return", "kpenter")
        if not by_user:
            active = next((w for w in self.desk.windows.list() if w["active"]), None)
            if risk := gate.risky_combo(c):
                self._ask(risk, tr("The assistant wants to press {combo}: {risk}. Allow it?", combo=combo, risk=tr(risk)))
            elif enter and gate.is_terminal(active) and (
                    gate.risky_shell(self._typed) or self._typed == "\x00"):
                known = self._typed != "\x00"
                self._ask("command", tr("The assistant wants to run a command in the terminal that changes something. Allow it?")
                          if known else tr("The assistant wants to repeat a command from the terminal's history. Allow it?"),
                          self._typed if known else "")
            elif enter and gate.is_chat(active):
                self._ask("sending", tr("The assistant wants to send a message in {window}. Allow it?", window=active['title'][:60]), self._typed)
            elif enter and active and (c == "enter" or c == "return"):
                focused = next((x for x in self._quietly(active) if x.get("focused") and not x.get("edit")), None)
                if focused and (risk := gate.risky_name(focused["name"])):
                    self._ask(risk, tr("The assistant wants to press “{name}”. Allow it?", name=focused['name']))
        self._done(self.desk.combo(combo))
        if enter or c in ("esc", "ctrl+c", "ctrl+u"):
            self._typed = ""
        elif c in ("up", "ctrl+r", "ctrl+p") and not self._typed:
            self._typed = "\x00"  # a command from the terminal's history: unknown to us

    # ---- controls by name ---------------------------------------------------------------------

    def _window(self, query: str | None) -> dict:
        wins = [w for w in self.desk.windows.list() if not w["minimized"]]
        if query and query.strip().lower() != "active":
            found = [w for w in self.desk.windows.find(query) if not w["minimized"]]
            if not found:
                raise Refused(tr("there is no open window “{name}”", name=query))
            return found[0]
        if not wins:
            raise Refused(tr("no window is open"))
        return next((w for w in wins if w["active"]), wins[0])

    def _quietly(self, window: dict) -> list[dict]:
        """Controls for a check: nothing when the application does not describe itself."""
        try:
            return self.controls.list(window, quick=True)
        except ControlsError as ex:
            log.debug("controls of %s: %s", window.get("app"), ex)
            return []

    def _check_point(self, step: dict) -> None:
        """Ask before a click at coordinates that would press something risky."""
        gx, gy = self.desk.to_global(self.desk.monitor(step.get("monitor")), step.get("x") or 0, step.get("y") or 0)
        w = next((w for w in self.desk.windows.list() if not w["minimized"]
                  and w["x"] <= gx < w["x"] + w["w"] and w["y"] <= gy < w["y"] + w["h"]), None)
        if w is None:
            return
        under = [c for c in self._quietly(w) if c["x"] <= gx < c["x"] + c["w"] and c["y"] <= gy < c["y"] + c["h"]]
        if under:
            self._check_control(min(under, key=lambda c: c["w"] * c["h"]), w)

    def _check_control(self, c: dict, w: dict) -> None:
        if not c.get("edit") and (risk := gate.risky_name(c["name"])) and not gate.named_by_user(self.said(), c["name"]):
            self._ask(risk, tr("The assistant wants to click “{name}” in {window}. Allow it?", name=c['name'][:60], window=w['title'][:60]))

    def _ask(self, risk: str, question: str, detail: str = "") -> None:
        if self.use_grant():
            return
        log.info("gate (%s): %s", risk, question)
        r = self.desk.confirm(question, 30, detail=detail.strip()[:300])
        if r["answer"] != "yes":
            said = f" They said: “{r['said']}”." if r.get("said") else ""
            raise Refused("the user did not answer the question: this was not done" if r["answer"] == "timeout" else
                          f"the user did not allow it: this was not done, and do not try it another way.{said}")

    def _describe(self, c: dict) -> dict:
        out = {k: c[k] for k in ("role", "name", "edit", "checked", "selected", "focused", "disabled") if k in c}
        at = self.desk.to_image(c["x"] + c["w"] / 2, c["y"] + c["h"] / 2)
        if at:
            out |= {"monitor": at[0].alias, "x": at[1], "y": at[2]}
        return out

    @staticmethod
    def _distinct(controls: list[dict]) -> list[dict]:
        """A link and the picture inside it are one thing to click."""
        def around(o: dict, c: dict) -> bool:
            return (o["x"] <= c["x"] + c["w"] / 2 <= o["x"] + o["w"] and o["y"] <= c["y"] + c["h"] / 2 <= o["y"] + o["h"])

        out: list[dict] = []
        for c in controls:
            if not any(o["name"] == c["name"] and (around(o, c) or around(c, o)) for o in out):
                out.append(c)
        return out

    def list_controls(self, window: str | None = None, query: str | None = None, limit: int = 80) -> dict:
        w = self._window(window)
        found = self._distinct(self.controls.list(w))
        total = len(found)
        if query:
            ranked = sorted(((name_score(query, c["name"]), i) for i, c in enumerate(found)), key=lambda t: (-t[0], t[1]))
            found = [found[i] for s, i in ranked if s > 0]
        return {"ok": True, "window": self.desk._window_info(w), "total": total, "controls": [
            self._describe(c) for c in found[:limit]]}

    def click_on(self, name: str, window: str | None = None, role: str | None = None, nth: int | None = None,
                 button: str = "click", by_user: bool = False) -> dict:
        """Click the control with this name. Several equally good ones: Refused, with the list."""
        if not words(name):
            raise Refused("give the name of what to click")
        w = self._window(window)
        kind = (role or "").lower()
        t0 = time.monotonic()
        listed = self._distinct(self.controls.list(w))
        log.debug("%d controls in %.2f s", len(listed), time.monotonic() - t0)
        all_ = [c for c in listed if not kind or kind in c["role"]
                or kind in ("field", "edit", "input") and (c.get("edit") or c["role"] == "combo box")]
        ranked = sorted(((name_score(name, c["name"]), i) for i, c in enumerate(all_)), key=lambda t: (-t[0], t[1]))
        best = [(s, all_[i]) for s, i in ranked if s >= 0.55]
        if not best:
            some = ", ".join(f"“{c['name'][:40]}”" for c in all_[:25] if c["name"])
            raise Refused(tr("{window} has no “{name}”. Among others it has: {names}", window=w['title'][:60], name=name, names=some or '–'))
        same = [c for s, c in best if best[0][0] - s < 0.05]
        if nth:
            if nth > len(same):
                raise Refused(f"only {len(same)} match")
            c = same[nth - 1]
        elif len(same) > 1 or (best[0][0] < 0.75 and len(best) > 1):
            some = same if len(same) > 1 else [c for _, c in best]
            raise Ambiguous("several match: " + "; ".join(
                f"{i}. {c['role']} “{c['name'][:50]}”" + (f" ({d['monitor']} {d['x']},{d['y']})" if "x" in (d := self._describe(c)) else "")
                for i, c in enumerate(some[:12], 1)) + ". Give a fuller name or nth", w, some)
        else:
            c = best[0][1]
        if c.get("disabled"):
            raise Refused(tr("“{name}” is disabled now", name=c['name']))
        if not by_user:
            self._check_control(c, w)
        self._click(w, c, button)
        return c

    def _click(self, w: dict, c: dict, button: str = "click") -> None:
        if not w["active"]:
            self.desk.windows.act(w["id"], "focus")
        at = self.desk.to_image(c["x"] + c["w"] / 2, c["y"] + c["h"] / 2)
        if at is None:
            raise Refused(tr("this is on a monitor the assistant does not use"))
        m, x, y = at
        k = m.scale
        box = {"type": "box", "monitor": m.alias, "color": "violet", "x": (c["x"] - m.x) * k, "y": (c["y"] - m.y) * k,
               "w": c["w"] * k, "h": c["h"] * k}
        threading.Thread(target=self._mark, args=(box,), daemon=True).start()
        self._done(self.desk.pointer(button if button in CLICKS else "click", m.alias, x, y))

    def _mark(self, box: dict) -> None:
        try:
            self.desk.draw([box], seconds=0.9, replace=False)
        except Exception as ex:  # noqa: BLE001 - only decoration
            log.debug("mark: %s", ex)

    # ---- numbers on the screen ------------------------------------------------------------------

    def show_numbers(self, window: dict | None = None, controls: list[dict] | None = None) -> int:
        """Put a number next to every control of the active window (or the given ones); how many."""
        w = window or self._window(None)
        found = controls or self._distinct(self.controls.list(w))
        found = [c for c in found if not (c["role"] in ("list item", "tree item", "table cell") and any(
            o is not c and 0 <= o["x"] - c["x"] < 30 and 0 <= o["y"] - c["y"] < 20 and o["w"] < c["w"] for o in found))]
        found = [c for c in found if self.desk.to_image(c["x"] + c["w"] / 2, c["y"] + c["h"] / 2)][:300]
        found.sort(key=lambda c: (round((c["y"] + c["h"] / 2) / 24), c["x"]))  # as one reads
        if not found:
            raise Refused(tr("there is nothing to click in this window"))
        ov = self.desk.overlay()
        if ov is None:
            raise Refused(tr("drawing on the screen does not work"))
        ov.show([{"type": "tags", "tags": [[c["x"], c["y"] - 4, str(i)] for i, c in enumerate(found, 1)]}],
                seconds=NUMBERS_S, tag="numbers")
        self._numbers = (time.monotonic(), w, found)
        return len(found)

    @property
    def numbers_shown(self) -> bool:
        return bool(self._numbers and time.monotonic() - self._numbers[0] < NUMBERS_S)

    def click_number(self, n: int) -> dict:
        if not self.numbers_shown:
            raise Refused(tr("there are no numbers on the screen"))
        assert self._numbers
        _, w, found = self._numbers
        if not 1 <= n <= len(found):
            raise Refused(tr("the numbers go from 1 to {last}", last=len(found)))
        self.hide_numbers()
        now = next((x for x in self.desk.windows.list() if x["id"] == w["id"]), None)
        if now is None or (now["x"], now["y"]) != (w["x"], w["y"]):
            raise Refused(tr("the window has changed: show the numbers again"))
        self._click(now, found[n - 1])
        return found[n - 1]

    def hide_numbers(self) -> None:
        self._numbers = None
        ov = self.desk.overlay()
        if ov:
            ov.clear("numbers")


class Ambiguous(Refused):
    def __init__(self, text: str, window: dict, controls: list[dict]) -> None:
        super().__init__(text)
        self.window, self.controls = window, controls
