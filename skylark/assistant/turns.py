"""The assistant's turns that are running now: stopping them, correcting them, and what they do.

T3's command line starts a turn and waits for it, but cannot interrupt one. Claude Code's hooks can:
hook.py (assistant/.claude/settings.json) reports every prompt, tool call and end of a turn to the
daemon, and carries the answer back:

- the user said stop: the next tool call ends the turn;
- the user corrected it: the next tool call is refused with their words as the reason, or, when the
  model was about to finish, it is told to go on with them;
- a shell command or a connector's tool that sends or deletes: the user is asked first.

The hooks run for every session in the assistant's project. Only those started by dictation are
known here (by the text of their prompt); the others pass untouched.
"""

from __future__ import annotations

import logging
import re
import threading
import time
from dataclasses import dataclass, field

from skylark.i18n import tr
from skylark.matching import fold

log = logging.getLogger("skylark.turns")

# Connectors' tools that act on the outside world. T3's and the desktop's own tools have their own rules.
_OUTSIDE = re.compile(r"^mcp__(?!skylark__)(?!t3-code__(?!t3_project_delete)).*"
                      r"(send|delete|trash|remove|share|publish|reply|post_|comment|pay|order|create_issue)", re.I)
_TEMP_RM = re.compile(r"\brm\s+(-\w+\s+)*((/tmp|\"?\$TMPDIR)/[^\s;&|]+\s*)+(?=$|[;&|])")

_STEPS = {
    "screen_look": "Looking at the screen", "screen_show": "Drawing on the screen", "open_url": "Opening a page",
    "find_page": "Looking for a page", "window": "Arranging a window", "window_list": "Checking the windows", "open_app": "Opening",
    "act": "Clicking and typing", "pointer": "Clicking", "click_on": "Clicking", "controls": "Looking for a button",
    "type_text": "Typing", "press_keys": "Pressing", "confirm": "Asking you", "routine": "Routine",
    "remember": "Remembering", "remind": "Setting a reminder", "notify_when_done": "Watching the thread",
    "Bash": "Running a command", "Read": "Reading a file", "Grep": "Searching files", "Glob": "Looking for files",
    "Edit": "Changing a file", "Write": "Writing a file", "WebSearch": "Searching the web", "WebFetch": "Reading a page",
    "Agent": "Asking a stronger model", "Task": "Asking a stronger model",
    "t3_thread_launch": "Starting a thread", "t3_thread_send": "Writing to a thread", "t3_thread_search": "Looking for a thread",
    "t3_thread_list": "Looking for a thread", "t3_thread_read": "Reading a thread", "t3_thread_organize": "Tidying up the thread",
    "t3_project_list": "Looking for a project",
}
_DETAIL = ("name", "query", "app", "window", "url", "title", "description", "combo", "question", "text", "pattern")
_SILENT = {"speak", "screen_clear", "ToolSearch", "TodoWrite"}


def describe(tool: str, args: dict) -> str | None:
    """A tool call in a few words for the screen; None = not worth showing."""
    short = tool.rsplit("__", 1)[-1]
    if short in _SILENT:
        return None
    step = tr(_STEPS.get(short, short.replace("_", " ")))
    detail = next((str(args[k]) for k in _DETAIL if isinstance(args.get(k), str) and args[k].strip()), "")
    detail = re.sub(r"^https?://(www\.)?", "", " ".join(detail.split()))
    return f"{step}: {detail[:70]}" if detail else step


@dataclass
class Turn:
    said: str  # the user's words
    prompt: str  # the whole message sent
    started: float = field(default_factory=time.monotonic)
    session: str | None = None
    halted: bool = False
    spoke: str = ""  # what it said aloud last: the written reply needs no showing
    corrections: list[str] = field(default_factory=list)
    refuse_until: float = 0.0  # tool calls sent together with the refused one


class Turns:
    def __init__(self, ask=None, gate_shell=lambda command: False, on_step=lambda turn, step: None) -> None:
        """``ask(question, detail)`` returns the confirmation's reply (desk.confirm)."""
        self.ask, self.gate_shell, self.on_step = ask, gate_shell, on_step
        self._lock = threading.Lock()
        self._running: list[Turn] = []
        self.granted = lambda: False  # a yes the assistant already got (hands.py)

    def start(self, said: str, prompt: str) -> Turn:
        turn = Turn(said, prompt)
        with self._lock:
            self._running.append(turn)
        return turn

    def finish(self, turn: Turn) -> list[str]:
        """The turn is over; returns corrections it never got to see."""
        with self._lock:
            if turn in self._running:
                self._running.remove(turn)
            return [] if turn.halted else turn.corrections

    def running(self) -> Turn | None:
        """The newest turn still at work."""
        with self._lock:
            return next((t for t in reversed(self._running) if not t.halted), None)

    def halt(self) -> int:
        """Stop every running turn at its next step; how many."""
        with self._lock:
            live = [t for t in self._running if not t.halted]
            for t in live:
                t.halted = True
        return len(live)

    def correct(self, text: str) -> bool:
        """Hand the user's words to the running turn. False when none is running. Words it never
        gets to see come back from ``finish``."""
        with self._lock:
            turn = next((t for t in reversed(self._running) if not t.halted), None)
            if turn is None:
                return False
            turn.corrections.append(text)
            turn.said += f" {text}"
            return True

    # ---- agents without hooks (Codex, Antigravity…) ---------------------------------------------

    def tool(self, command: str, msg: dict) -> str | None:
        """A desktop tool is about to run. A turn no hook has reported gets the stop and the user's
        corrections here, as the tool's refusal; its other tools stay out of reach."""
        with self._lock:
            turn = next((t for t in reversed(self._running) if t.session is None), None)
            if turn is None:
                return None
            if turn.halted:
                return "Not run: the user said stop. End your turn now, without another tool call."
            words, turn.corrections = " ".join(turn.corrections), []
        if words:
            return (f"Not run: the user has just said: “{words}”. Take it into account (it may change or replace "
                    "what you were doing), then go on.")
        name = {"pointer": "pointer", "screen": "screen_look", "overlay": "screen_show", "windows": "window_list",
                "keys": "press_keys"}.get(command, command)
        args = {**msg, "window": msg.get("query") if command == "window" else msg.get("window")}
        if name not in ("cursor", "monitors") and (step := describe(name, args)):
            self.on_step(turn, step)
        return None

    # ---- hooks --------------------------------------------------------------------------------

    def hook(self, msg: dict) -> dict:
        """What hook.py should print: {} = nothing."""
        event, session = msg.get("event"), str(msg.get("session") or "")
        if event == "UserPromptSubmit":
            text = _squeeze(str(msg.get("prompt") or ""))
            with self._lock:
                turn = next((t for t in self._running if t.session is None and _squeeze(t.prompt) in text), None)
                if turn:
                    turn.session = session
            return {"continue": False, "stopReason": tr("The user stopped it.")} if turn and turn.halted else {}
        with self._lock:
            turn = next((t for t in reversed(self._running) if t.session == session), None)
            if turn is None:
                return {}
            words, now = "", time.monotonic()
            if turn.corrections and not turn.halted:
                words = " ".join(turn.corrections)
                turn.corrections = []
                turn.refuse_until = now + 0.7
        if event == "Stop":
            if not words:
                return {}
            log.info("correction handed over at the end of the turn")
            return {"decision": "block", "reason": f"The user has just added, before you finished: “{words}”. Do that now, "
                                                   "then answer about the whole."}
        if event != "PreToolUse":
            return {}
        if turn.halted:
            return {"continue": False, "stopReason": tr("The user stopped it.")}
        if words or now < turn.refuse_until:
            log.info("correction handed over instead of %s", msg.get("tool"))
            return _deny(f"Not run: the user has just said: “{words}”. Take it into account (it may change or replace what "
                         "you were doing), then go on." if words else "Not run: see the user's new words in the other result.")
        tool, args = str(msg.get("tool") or ""), msg.get("input") if isinstance(msg.get("input"), dict) else {}
        step = describe(tool, args)
        if step:
            self.on_step(turn, step)
        return self._gate(tool, args)

    def _gate(self, tool: str, args: dict) -> dict:
        command = _TEMP_RM.sub("", str(args.get("command") or "")) if tool == "Bash" else ""
        if tool == "Bash" and self.gate_shell(command):
            question, detail = tr("The assistant wants to run a command that changes something. Allow it?"), str(args["command"])
        elif _OUTSIDE.match(tool):
            question = tr("The assistant wants to send or delete something through a connected service. Allow it?")
            detail = f"{tool.split('__')[1]}: {tool.rsplit('__', 1)[-1]}"
        else:
            return {}
        if self.ask is None or self.granted():
            return {}
        reply = self.ask(question, detail)
        if reply.get("answer") == "yes":
            return {}
        said = f" They said: “{reply['said']}”." if reply.get("said") else ""
        return _deny("The user did not allow this" + (" (no answer)." if reply.get("answer") == "timeout" else ".")
                     + said + " Do not try it another way; say what was not done.")


def wants_answer(said: str) -> bool:
    """A question, or a request to be told something: silence would be no answer."""
    return "?" in said or bool(re.search(r"\b(powiedz|przeczytaj|opowiedz|wyjasnij|wytlumacz|tell me|read|explain)\b|"
                                         r"^\W*(what|how|who|why|where|which|is|are|does|did)\b", fold(said)))


def _deny(reason: str) -> dict:
    return {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                   "permissionDecisionReason": reason}}


def _squeeze(text: str) -> str:
    return " ".join(text.split())
