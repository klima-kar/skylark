import functools
import logging
import re
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from skylark import languages
from skylark.assistant.steps import describe, describe_command
from skylark.i18n import tr
from skylark.matching import fold

log = logging.getLogger("skylark.turns")

PARALLEL_CALLS_SECONDS = 0.7

Message = dict[str, Any]
Reply = dict[str, Any]

_CONNECTOR_ACTING_OUTSIDE = re.compile(
    r"^mcp__(?!skylark__)(?!t3-code__(?!t3_project_delete)).*"
    r"(send|delete|trash|remove|share|publish|reply|post_|comment|pay|order|create_issue)",
    re.IGNORECASE,
)
_REMOVAL_OF_TEMPORARY_FILES = re.compile(r"\brm\s+(-\w+\s+)*((/tmp|\"?\$TMPDIR)/[^\s;&|]+\s*)+(?=$|[;&|])")


@dataclass(eq=False)
class Turn:
    said: str
    prompt: str
    session: str | None = None
    halted: bool = False
    spoke: str = ""
    corrections: list[str] = field(default_factory=list)
    refuse_until: float = 0.0


class Turns:
    def __init__(
        self,
        ask: Callable[[str, str], Reply] | None = None,
        gate_shell: Callable[[str], bool] = lambda _command: False,
        on_step: Callable[[Turn, str], None] = lambda _turn, _step: None,
    ) -> None:
        self.ask = ask
        self.gate_shell = gate_shell
        self.on_step = on_step
        self.granted: Callable[[], bool] = lambda: False
        self._lock = threading.Lock()
        self._running: list[Turn] = []

    def start(self, said: str, prompt: str) -> Turn:
        turn = Turn(said, prompt)
        with self._lock:
            self._running.append(turn)
        return turn

    def finish(self, turn: Turn) -> list[str]:
        with self._lock:
            if turn in self._running:
                self._running.remove(turn)
            return [] if turn.halted else turn.corrections

    def running(self) -> Turn | None:
        with self._lock:
            return self._newest(lambda turn: not turn.halted)

    def halt(self) -> int:
        with self._lock:
            active = [turn for turn in self._running if not turn.halted]
            for turn in active:
                turn.halted = True
        return len(active)

    def correct(self, text: str) -> bool:
        with self._lock:
            turn = self._newest(lambda turn: not turn.halted)
            if turn is None:
                return False
            turn.corrections.append(text)
            turn.said += f" {text}"
            return True

    def tool(self, command: str, message: Message) -> str | None:
        with self._lock:
            turn = self._newest(lambda turn: turn.session is None)
        if turn is None:
            return None
        if turn.halted:
            return "Not run: the user said stop. End your turn now, without another tool call."
        if words := self._take_corrections(turn):
            return _refusal(words)
        self._show(turn, describe_command(command, message))
        return None

    def hook(self, message: Message) -> Reply:
        session = str(message.get("session") or "")
        if message.get("event") == "UserPromptSubmit":
            return self._on_prompt(session, str(message.get("prompt") or ""))
        with self._lock:
            turn = self._newest(lambda turn: turn.session == session)
        if turn is None:
            return {}
        match message.get("event"):
            case "PreToolUse":
                return self._on_tool(turn, str(message.get("tool") or ""), message.get("input"))
            case "Stop":
                return self._on_end(turn)
            case _:
                return {}

    def _on_prompt(self, session: str, prompt: str) -> Reply:
        text = _squeezed(prompt)
        with self._lock:
            unclaimed = (turn for turn in self._running if turn.session is None)
            turn = next((turn for turn in unclaimed if _squeezed(turn.prompt) in text), None)
            if turn is None:
                return {}
            turn.session = session
        return _stopped() if turn.halted else {}

    def _on_end(self, turn: Turn) -> Reply:
        words = self._take_corrections(turn)
        if not words:
            return {}
        log.info("correction handed over at the end of the turn")
        added = f"The user has just added, before you finished: “{words}”."
        return {"decision": "block", "reason": f"{added} Do that now, then answer about the whole."}

    def _on_tool(self, turn: Turn, tool: str, arguments: Any) -> Reply:
        if turn.halted:
            return _stopped()
        if words := self._take_corrections(turn):
            log.info("correction handed over instead of %s", tool)
            return _denied(_refusal(words))
        if time.monotonic() < turn.refuse_until:
            return _denied("Not run: see the user's new words in the other result.")
        arguments = arguments if isinstance(arguments, dict) else {}
        self._show(turn, describe(tool, arguments))
        return self._ask_before(tool, arguments)

    def _ask_before(self, tool: str, arguments: dict[str, Any]) -> Reply:
        question = self._question(tool, arguments)
        if question is None or self.ask is None or self.granted():
            return {}
        reply = self.ask(*question)
        if reply.get("answer") == "yes":
            return {}
        unanswered = " (no answer)" if reply.get("answer") == "timeout" else ""
        said = f" They said: “{reply['said']}”." if reply.get("said") else ""
        advice = "Do not try it another way; say what was not done."
        return _denied(f"The user did not allow this{unanswered}.{said} {advice}")

    def _question(self, tool: str, arguments: dict[str, Any]) -> tuple[str, str] | None:
        if tool == "Bash":
            command = str(arguments.get("command") or "")
            if not self.gate_shell(_REMOVAL_OF_TEMPORARY_FILES.sub("", command)):
                return None
            return tr("The assistant wants to run a command that changes something. Allow it?"), command
        if _CONNECTOR_ACTING_OUTSIDE.match(tool):
            names = tool.split("__")
            question = tr(
                "The assistant wants to send or delete something through a connected service. Allow it?"
            )
            return question, f"{names[1]}: {names[-1]}"
        return None

    def _take_corrections(self, turn: Turn) -> str:
        with self._lock:
            if turn.halted or not turn.corrections:
                return ""
            words, turn.corrections = " ".join(turn.corrections), []
            turn.refuse_until = time.monotonic() + PARALLEL_CALLS_SECONDS
            return words

    def _newest(self, fits: Callable[[Turn], bool]) -> Turn | None:
        return next(filter(fits, reversed(self._running)), None)

    def _show(self, turn: Turn, step: str | None) -> None:
        if step:
            self.on_step(turn, step)


def wants_answer(said: str) -> bool:
    return "?" in said or bool(_asking().search(fold(said)))


def wants_to_stop(said: str) -> bool:
    return " ".join(re.findall(r"\w+", fold(said))) in _stopping()


@functools.cache
def _stopping() -> frozenset[str]:
    return frozenset(fold(words) for each in languages.every("assistant").values() for words in each["stop"])


@functools.cache
def _asking() -> re.Pattern[str]:
    requests = _alternatives("answer_requests")
    openings = _alternatives("question_openings")
    return re.compile(rf"\b({requests})\b|^\W*({openings})\b")


def _alternatives(key: str) -> str:
    phrases = [phrase for words in languages.every("assistant").values() for phrase in words.get(key, [])]
    return "|".join(re.escape(fold(phrase)) for phrase in phrases)


def _refusal(words: str) -> str:
    return (
        f"Not run: the user has just said: “{words}”. Take it into account "
        "(it may change or replace what you were doing), then go on."
    )


def _stopped() -> Reply:
    return {"continue": False, "stopReason": tr("The user stopped it.")}


def _denied(reason: str) -> Reply:
    return {
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "deny",
            "permissionDecisionReason": reason,
        }
    }


def _squeezed(text: str) -> str:
    return " ".join(text.split())
