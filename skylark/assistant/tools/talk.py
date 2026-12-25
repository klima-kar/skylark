from skylark.assistant.tools.exchange import ANSWER_SECONDS, ToolError, ask
from skylark.assistant.tools.parameters import Flag, Number, Text
from skylark.assistant.tools.tool import Effect, tool

MOST_CHARACTERS = 200
SLOWEST_CHARACTERS_PER_SECOND = 5
LONGEST_SPEECH_SECONDS = 300.0
CONFIRM_MARGIN_SECONDS = 10


@tool(
    "Speak",
    "Say something aloud: the ONLY way the user hears you. For what they can't see or would miss: an "
    "answer, a failure, something you need, a result after a long wait. Not for what they see happen. One "
    "short sentence, the answer first; no greeting, no repeating the request, no offers.",
    Effect.CAN_BE_UNDONE,
    text=Text(required=True),
    wait=Flag("Return only after the speech has finished.", default=False),
    long=Flag(
        f"Allow over {MOST_CHARACTERS} characters: only when the user asked you to read or explain "
        "something.",
        default=False,
    ),
)
def speak(text: str, wait: bool, long: bool) -> str:
    if len(text) > MOST_CHARACTERS and not long:
        raise ToolError(
            f"nothing was said: {len(text)} characters is too long to listen to (max {MOST_CHARACTERS}). "
            "Say only the answer, in one short sentence. long=true is only for when the user asked you to "
            "read or explain something"
        )
    speech = len(text) / SLOWEST_CHARACTERS_PER_SECOND if wait else 0
    timeout = min(LONGEST_SPEECH_SECONDS, ANSWER_SECONDS + speech)
    reply = ask({"cmd": "speak", "text": text, "wait": wait}, timeout)
    if reply.get("muted"):
        return "ok, but the user has switched the voice off: it was shown on their screen instead"
    return "ok, spoken" if wait else "ok, speaking"


@tool(
    "Ask for confirmation",
    "Ask the user yes or no, on screen and aloud; they click or say it. MUST be called before anything "
    "final: sending, posting, buying, deleting, submitting, updating or restarting a system, closing "
    "unsaved work, a button without a telling name. Also when the command may be misheard and one reading "
    "cannot be undone. Only 'yes' means go on, for that one action. Ask in the user's language.",
    Effect.ONLY_READS,
    question=Text(required=True),
    timeout_seconds=Number(default=30, minimum=5, maximum=300),
)
def confirm(question: str, timeout_seconds: float) -> str:
    message = {"cmd": "confirm", "text": question, "timeout": timeout_seconds}
    reply = ask(message, timeout_seconds + CONFIRM_MARGIN_SECONDS)
    match reply.get("answer"), reply.get("said"):
        case "yes", _:
            return "yes - the user confirmed"
        case "no", str(said) if said:
            return (
                f'no - do not do it as asked. The user answered: "{said}". If that asks for something else '
                "(first a backup, a change), do that and then confirm again"
            )
        case "no", _:
            return "no - the user declined; do not do it"
        case "timeout", _:
            return "timeout - no answer; treat it as no and do not do it"
        case answer, _:
            raise ToolError(f"unexpected answer from the daemon: {answer!r}")
