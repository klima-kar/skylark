import logging
import time
from collections.abc import Callable
from datetime import datetime
from typing import Any

from skylark import paths
from skylark.assistant.later import Later
from skylark.daemon import notifications
from skylark.daemon.background import in_thread, launch
from skylark.daemon.feedback import Feedback
from skylark.daemon.messages import Message, Reply, failure, text
from skylark.daemon.threads import Threads
from skylark.i18n import tr
from skylark.voice.speech_text import first_paragraph

REMINDER_SECONDS = 20
THREAD_SECONDS = 12
THREAD_NOTIFICATION_SECONDS = 30
WAIT_FOR_SILENCE_SECONDS = 0.3

log = logging.getLogger("skylark")


class Reminders:
    def __init__(
        self,
        threads: Threads,
        feedback: Feedback,
        user_is_speaking: Callable[[], bool],
        screen_is_locked: Callable[[], bool],
    ) -> None:
        self._hud = feedback.hud
        self._voice = feedback.voice
        self._chimes = feedback.chimes
        self._user_is_speaking = user_is_speaking
        self._screen_is_locked = screen_is_locked
        self.later = Later(
            paths.STATE_DIR / "later.json", self._remind, self._thread_ended, threads.show, self._bad_moment
        )

    def remind(self, message: Message) -> Reply:
        if message.get("cancel"):
            return {"ok": True, "cancelled": self.later.cancel_reminders()}
        try:
            at = _moment(message)
        except ValueError:
            return failure("at: give the date and time like 2026-01-31T18:30")
        if at <= time.time():
            return failure(f"that time has passed (it is {_date_and_time(time.time())} now)")
        self.later.remind(at, text(message, "text"))
        return {"ok": True, "at": _date_and_time(at)}

    def watch(self, message: Message) -> Reply:
        try:
            watched = self.later.watch(text(message, "thread"), text(message, "title"))
        except Exception as error:
            return failure(f"T3 does not know this thread here (only threads on this computer): {error}")
        return {"ok": True, "title": watched["title"]}

    def close(self) -> None:
        self.later.close()

    def _bad_moment(self) -> bool:
        return bool(self._user_is_speaking() or self._voice.speaking or self._screen_is_locked())

    def _remind(self, reminder: dict[str, Any]) -> None:
        about = reminder["text"]
        shown = about or tr("The time is up.")
        log.info("reminder: %s", shown)
        while self._user_is_speaking():
            time.sleep(WAIT_FOR_SILENCE_SECONDS)
        self._chimes.play("sent")
        notifications.urgent(tr("Reminder"), shown, icon="alarm-symbolic")
        self._hud.show(shown, tr("Reminder"), kind="stop", seconds=REMINDER_SECONDS, here=True)
        self._voice.say(tr("A reminder: {text}", text=about) if about else shown)

    def _thread_ended(self, watch: dict[str, Any], report: dict[str, Any]) -> None:
        thread = report["thread"]
        log.info("thread %s: %s", watch["id"], thread.get("status"))
        status = "waits" if thread.get("pendingRequestCount") else thread.get("status")
        said = "" if status == "waits" else first_paragraph(_last_reply(report))
        headline, aloud = _announcement(status, watch["title"], said)
        title = f"{watch['title']}: {headline}"
        self._hud.show(title, said, kind="ok", busy=False, seconds=THREAD_SECONDS, here=True)
        in_thread(self._offer_to_open, title, said, thread.get("link"))
        self._voice.say(aloud)

    def _offer_to_open(self, title: str, said: str, link: str | None) -> None:
        buttons = {"open": tr("Open the thread")}
        if notifications.ask(title, said, buttons, THREAD_NOTIFICATION_SECONDS) == "open" and link:
            launch("xdg-open", link)


def _moment(message: Message) -> float:
    if message.get("at"):
        return datetime.fromisoformat(str(message["at"])).timestamp()
    return time.time() + float(message.get("seconds") or 0)


def _date_and_time(moment: float) -> str:
    return f"{datetime.fromtimestamp(moment):%Y-%m-%d %H:%M}"


def _last_reply(report: dict[str, Any]) -> str:
    messages = reversed(report.get("messages") or [])
    return next((message["text"] for message in messages if message.get("role") == "assistant"), "")


def _announcement(status: str | None, title: str, said: str) -> tuple[str, str]:
    match status:
        case "waits":
            aloud = tr("The thread {title} is waiting for your answer.", title=title)
            return tr("waits for your answer"), aloud
        case "failed":
            aloud = tr("The thread {title} ended with an error. {said}", title=title, said=said)
            return tr("ended with an error"), aloud
        case "interrupted" | "cancelled":
            return tr("was stopped"), tr("The thread {title} was stopped. {said}", title=title, said=said)
        case _:
            return tr("done"), tr("The thread {title} is done. {said}", title=title, said=said)
