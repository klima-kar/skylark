import json
import logging
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any, TypedDict

log = logging.getLogger("skylark.later")

POLL_SECONDS = 12
RETRY_SECONDS = 5
GIVE_UP_SECONDS = 24 * 3600
ENDED = {"completed", "failed", "interrupted", "cancelled", "idle"}
END_READINGS_TO_BELIEVE = 2

ThreadReport = dict[str, Any]


class Reminder(TypedDict):
    at: float
    text: str


class Watch(TypedDict):
    id: str
    title: str
    since: float
    ended: int


class Later:
    def __init__(
        self,
        path: Path,
        remind: Callable[[Reminder], None],
        thread_done: Callable[[Watch, ThreadReport], None],
        show_thread: Callable[[str], ThreadReport],
        quiet: Callable[[], bool] = lambda: False,
    ) -> None:
        self.path = path
        self._tell_reminder = remind
        self._tell_thread_done = thread_done
        self._show_thread = show_thread
        self._quiet = quiet
        self._changed = threading.Condition()
        self._closed = False
        self._next_poll = 0.0
        self.reminders, self.watches = _stored(path)
        threading.Thread(target=self._run, daemon=True, name="later").start()

    def remind(self, at: float, text: str) -> Reminder:
        reminder = Reminder(at=at, text=text.strip())
        with self._changed:
            self.reminders = sorted([*self.reminders, reminder], key=lambda item: item["at"])
            self._save()
            self._changed.notify()
        return reminder

    def cancel_reminders(self) -> int:
        with self._changed:
            cancelled, self.reminders = len(self.reminders), []
            self._save()
        return cancelled

    def watch(self, thread_id: str, title: str = "") -> Watch:
        thread = self._show_thread(thread_id)["thread"]
        name = title.strip() or thread.get("title") or ""
        watch = Watch(id=thread["threadId"], title=name, since=time.time(), ended=0)
        with self._changed:
            self.watches = [*self._watches_without(watch), watch]
            self._save()
            self._changed.notify()
        return watch

    def close(self) -> None:
        with self._changed:
            self._closed = True
            self._changed.notify()

    def _run(self) -> None:
        while not self._closed:
            self._sleep_until_needed()
            if self._closed:
                return
            try:
                self._tell_due_reminders()
                self._poll_threads()
            except Exception:
                log.exception("later")
                time.sleep(RETRY_SECONDS)

    def _sleep_until_needed(self) -> None:
        with self._changed:
            moments = [reminder["at"] for reminder in self.reminders[:1]]
            if self.watches:
                moments.append(self._next_poll)
            pause = min(moments) - time.time() if moments else None
            if not self._closed and (pause is None or pause > 0):
                self._changed.wait(pause)

    def _tell_due_reminders(self) -> None:
        now = time.time()
        with self._changed:
            due = [reminder for reminder in self.reminders if reminder["at"] <= now]
            if due:
                self.reminders = [reminder for reminder in self.reminders if reminder["at"] > now]
                self._save()
        for reminder in due:
            self._tell_reminder(reminder)

    def _poll_threads(self) -> None:
        if not self.watches or time.time() < self._next_poll:
            return
        for watch in list(self.watches):
            self._look_at(watch)
        self._next_poll = time.time() + POLL_SECONDS

    def _look_at(self, watch: Watch) -> None:
        try:
            report = self._show_thread(watch["id"])
        except Exception as error:
            log.info("watch %s: %s", watch["id"], error)
            if time.time() - watch["since"] > GIVE_UP_SECONDS:
                self._drop(watch)
            return
        watch["ended"] = watch["ended"] + 1 if _needs_the_user(report["thread"]) else 0
        if watch["ended"] >= END_READINGS_TO_BELIEVE and not self._quiet():
            self._drop(watch)
            self._tell_thread_done(watch, report)

    def _drop(self, watch: Watch) -> None:
        with self._changed:
            self.watches = self._watches_without(watch)
            self._save()

    def _watches_without(self, watch: Watch) -> list[Watch]:
        return [other for other in self.watches if other["id"] != watch["id"]]

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        content = {"reminders": self.reminders, "watches": self.watches}
        self.path.write_text(json.dumps(content, ensure_ascii=False), encoding="utf-8")


def _stored(path: Path) -> tuple[list[Reminder], list[Watch]]:
    try:
        content = json.loads(path.read_text(encoding="utf-8"))
        return list(content["reminders"]), list(content["watches"])
    except (OSError, ValueError, KeyError, TypeError):
        return [], []


def _needs_the_user(thread: dict[str, Any]) -> bool:
    return bool(thread.get("pendingRequestCount")) or thread.get("status") in ENDED
