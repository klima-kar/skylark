from datetime import datetime
from functools import cache
from gettext import c2py
from typing import Any

from skylark import languages

_FIRST_MINUTES = range(1, 10)
_SECONDS_IN_MINUTE, _SECONDS_IN_HOUR = 60, 3600


def spoken_time(moment: datetime, language: str = languages.SOURCE) -> str:
    wording = _wording(language)
    sentences = wording["time"]
    if moment.minute in _FIRST_MINUTES:
        sentence = sentences["first_minutes"]
    elif moment.minute:
        sentence = sentences["other_minutes"]
    elif moment.hour:
        sentence = sentences["full_hour"]
    else:
        sentence = sentences.get("midnight", sentences["full_hour"])
    hours = wording.get("hours", range(24))
    return sentence.format(clock=f"{moment:%H:%M}", hour=hours[moment.hour], minute=moment.minute)


def spoken_date(moment: datetime, language: str = languages.SOURCE) -> str:
    wording = _wording(language)
    days = wording.get("days", range(1, 32))
    return wording["date"].format(
        weekday=wording["weekdays"][moment.weekday()],
        month=wording["months"][moment.month - 1],
        day=days[moment.day - 1],
    )


def spoken_span(seconds: float, language: str = languages.SOURCE) -> str:
    span = _wording(language)["span"]
    unit, amount = _in_largest_unit(round(seconds))
    return span[unit][c2py(span["plural"])(amount)].format(n=amount)


def _in_largest_unit(seconds: int) -> tuple[str, int]:
    if seconds >= _SECONDS_IN_HOUR and seconds % _SECONDS_IN_HOUR == 0:
        return "hour", seconds // _SECONDS_IN_HOUR
    if seconds >= _SECONDS_IN_MINUTE:
        return "minute", round(seconds / _SECONDS_IN_MINUTE)
    return "second", seconds


@cache
def _wording(language: str) -> dict[str, Any]:
    return languages.load(language, "clock") or languages.load(languages.SOURCE, "clock")
