from collections.abc import Callable
from typing import Any

from skylark.commands.grammar import grammar
from skylark.commands.sentence import Sentence

type Intent = dict[str, Any]
type Builder = Callable[..., Intent | None]

_SCROLL_STEPS = {"little": 4, "some": 8, "much": 20}
_WHOLE_PAGE = 150
_VOLUME_STEP, _LOUDEST = 10, 100


def _always(**intent: Any) -> Builder:
    return lambda: dict(intent)


def _active_window(action: str) -> Builder:
    return _always(do="window", query="active", action=action)


def _browser(combo: str) -> Builder:
    return _always(do="tab", combo=combo)


def _media(what: str) -> Builder:
    return _always(do="media", what=what)


def _scroll(direction: str, amount: str = "some") -> Intent:
    steps = _SCROLL_STEPS[amount]
    return {"do": "scroll", "amount": steps if direction == "down" else -steps}


def _scroll_by_pages(direction: str, amount: str = "much") -> Intent:
    return _scroll(direction, amount)


def _half(side: str) -> Intent:
    return {"do": "window", "query": "active", "action": f"{side}_half"}


def _move(side: str, name: str = "active", then: str = "move") -> Intent:
    return {"do": "window", "query": name, "action": then, "monitor": side}


def _close(name: str) -> Intent:
    return {"do": "window", "query": name, "action": "close"}


def _louder(percentage: int = _VOLUME_STEP) -> Intent | None:
    return {"do": "volume", "delta": percentage} if 0 < percentage <= _LOUDEST else None


def _quieter(percentage: int = _VOLUME_STEP) -> Intent | None:
    return {"do": "volume", "delta": -percentage} if 0 < percentage <= _LOUDEST else None


def _volume(percentage: int) -> Intent | None:
    return {"do": "volume", "level": percentage} if percentage <= _LOUDEST else None


def _number(number: int) -> Intent:
    return {"do": "number", "n": number}


def _click(name: str, kind: str = "") -> Intent:
    if not kind and (control := grammar().read("control", Sentence.of(name))):
        name, kind = control["text"], control["kind_said_last"]
    return {"do": "click", "name": name} | ({"kind": kind} if kind else {})


def _remind(duration: int, text: str = "") -> Intent | None:
    return {"do": "remind", "seconds": duration, "text": text} if duration else None


def _remember(text: str) -> Intent:
    return {"do": "remember", "text": text}


def _save_routine(name: str) -> Intent:
    return {"do": "save_routine", "name": name}


def _search_youtube(text: str) -> Intent:
    return {"do": "search", "where": "youtube", "query": text}


def _search_web(text: str) -> Intent:
    return {"do": "search", "where": "web", "query": text}


def _open(name: str, side: str | None = None, **targets: str) -> Intent:
    return {"do": "open", "query": name, "monitor": side, "page": "page" in targets.values()}


def _visit(name: str, side: str | None = None, **_targets: str) -> Intent:
    return {"do": "open", "query": name, "monitor": side, "page": True}


def _show(name: str, side: str | None = None) -> Intent:
    return {"do": "show", "query": name, "monitor": side}


BUILDERS_BY_PRECEDENCE: dict[str, Builder] = {
    "stop": _always(do="stop"),
    "scroll": _scroll,
    "scroll_by_pages": _scroll_by_pages,
    "scroll_to_the_end": _always(do="scroll", amount=_WHOLE_PAGE),
    "scroll_to_the_start": _always(do="scroll", amount=-_WHOLE_PAGE),
    "minimize": _active_window("minimize"),
    "maximize": _active_window("maximize"),
    "restore": _active_window("restore"),
    "fullscreen": _active_window("fullscreen"),
    "close_active": _active_window("close"),
    "half": _half,
    "move": _move,
    "close_tab": _browser("ctrl+w"),
    "new_tab": _browser("ctrl+t"),
    "reopen_tab": _browser("ctrl+shift+t"),
    "next_tab": _browser("ctrl+tab"),
    "previous_tab": _browser("ctrl+shift+tab"),
    "reload": _browser("f5"),
    "back": _browser("alt+left"),
    "louder": _louder,
    "quieter": _quieter,
    "mute": _always(do="volume", mute=True),
    "unmute": _always(do="volume", mute=False),
    "volume": _volume,
    "voice_louder": _always(do="voice", volume=0.1),
    "voice_quieter": _always(do="voice", volume=-0.1),
    "voice_faster": _always(do="voice", speed=0.25),
    "voice_slower": _always(do="voice", speed=-0.25),
    "repeat": _always(do="repeat"),
    "pause": _media("Pause"),
    "play": _media("Play"),
    "next_track": _media("Next"),
    "previous_track": _media("Previous"),
    "show_numbers": _always(do="numbers"),
    "clear": _always(do="clear"),
    "number": _number,
    "click": _click,
    "time": _always(do="time"),
    "date": _always(do="date"),
    "remind": _remind,
    "remember": _remember,
    "save_routine": _save_routine,
    "search_youtube": _search_youtube,
    "search_web": _search_web,
    "lock": _always(do="lock"),
    "again": _always(do="again"),
    "close": _close,
    "visit": _visit,
    "open": _open,
    "show": _show,
}
