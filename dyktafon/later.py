"""Things that happen without the user asking right then: reminders, and word that a T3 thread is done.

Both survive a restart of the daemon (a JSON file in the state directory).
"""

from __future__ import annotations

import json
import logging
import threading
import time
from pathlib import Path

log = logging.getLogger("dyktafon.later")

POLL_S = 12
ENDED = {"completed", "failed", "interrupted", "cancelled", "idle"}


class Later:
    def __init__(self, path: Path, remind, thread_done, show_thread, quiet=lambda: False) -> None:
        """``remind(item)`` and ``thread_done(item, thread)`` tell the user; ``show_thread(id)`` returns
        T3's JSON for a thread or raises; while ``quiet()`` nothing is said (recording, locked screen)."""
        self.path, self._remind, self._done, self._show, self._quiet = path, remind, thread_done, show_thread, quiet
        self._cv = threading.Condition()
        self.reminders: list[dict] = []
        self.watches: list[dict] = []
        try:
            data = json.loads(path.read_text())
            self.reminders, self.watches = list(data["reminders"]), list(data["watches"])
        except (OSError, ValueError, KeyError, TypeError):
            pass
        self._closed = False
        self._thread = threading.Thread(target=self._run, daemon=True, name="later")
        self._thread.start()

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps({"reminders": self.reminders, "watches": self.watches}, ensure_ascii=False))

    def remind(self, at: float, text: str) -> dict:
        item = {"at": at, "text": text.strip()}
        with self._cv:
            self.reminders = sorted([*self.reminders, item], key=lambda r: r["at"])
            self._save()
            self._cv.notify()
        return item

    def cancel_reminders(self) -> int:
        with self._cv:
            n, self.reminders = len(self.reminders), []
            self._save()
        return n

    def watch(self, thread_id: str, title: str = "") -> dict:
        """Tell the user when this thread's work ends. Raises when T3 does not know the thread."""
        t = self._show(thread_id)["thread"]
        item = {"id": t["threadId"], "title": title.strip() or t.get("title") or "", "since": time.time(), "ended": 0}
        with self._cv:
            self.watches = [w for w in self.watches if w["id"] != item["id"]] + [item]
            self._save()
            self._cv.notify()
        return item

    def close(self) -> None:
        self._closed = True
        with self._cv:
            self._cv.notify()

    # ---- the thread -----------------------------------------------------------------------------

    def _run(self) -> None:
        poll_at = 0.0
        while not self._closed:
            with self._cv:
                waits = [r["at"] - time.time() for r in self.reminders[:1]]
                if self.watches:
                    waits.append(poll_at - time.time())
                if not waits or min(waits) > 0:
                    self._cv.wait(min(waits, default=None))  # type: ignore[arg-type]
            if self._closed:
                return
            try:
                self._due()
                if self.watches and time.time() >= poll_at:
                    self._poll()
                    poll_at = time.time() + POLL_S
            except Exception:  # noqa: BLE001
                log.exception("later")
                time.sleep(5)

    def _due(self) -> None:
        now = time.time()
        with self._cv:
            due = [r for r in self.reminders if r["at"] <= now]
            if due:
                self.reminders = [r for r in self.reminders if r["at"] > now]
                self._save()
        for r in due:
            self._remind(r)

    def _poll(self) -> None:
        for w in list(self.watches):
            try:
                data = self._show(w["id"])
            except Exception as ex:  # noqa: BLE001 - T3 may be restarting
                log.info("watch %s: %s", w["id"], ex)
                if time.time() - w["since"] > 86400:
                    self._drop(w)
                continue
            t = data["thread"]
            asks = bool(t.get("pendingRequestCount"))
            # WHY twice: a thread that was just written to can still show the end of its previous turn.
            w["ended"] = w["ended"] + 1 if asks or t.get("status") in ENDED else 0
            if w["ended"] >= 2 and not self._quiet():
                self._drop(w)
                self._done(w, data)

    def _drop(self, w: dict) -> None:
        with self._cv:
            self.watches = [x for x in self.watches if x["id"] != w["id"]]
            self._save()


class Routines:
    """Named lists of steps the user can start by saying the name."""

    def __init__(self, path: Path) -> None:
        self.path = path

    def all(self) -> dict[str, list[dict]]:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            return {str(k): list(v) for k, v in data.items()}
        except (OSError, ValueError, AttributeError, TypeError):
            return {}

    def _write(self, data: dict) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    def save(self, name: str, steps: list[dict]) -> bool:
        """True when it replaced one with this name."""
        data = self.all()
        old = next((k for k in data if k.lower() == name.strip().lower()), None)
        if old:
            del data[old]
        self._write({**data, name.strip(): steps})
        return bool(old)

    def delete(self, name: str) -> bool:
        data = self.all()
        old = next((k for k in data if k.lower() == name.strip().lower()), None)
        if old:
            del data[old]
            self._write(data)
        return bool(old)
