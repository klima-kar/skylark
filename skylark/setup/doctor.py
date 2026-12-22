import json
from collections.abc import Callable, Iterator
from dataclasses import asdict

from skylark import config as settings
from skylark.config import Config, Problem
from skylark.i18n import tr
from skylark.setup import assistant_checks, desktop_checks, speech_checks
from skylark.setup.check import Check

_CHECKS: tuple[Callable[[Config], Iterator[Check]], ...] = (
    desktop_checks.session,
    desktop_checks.system_packages,
    desktop_checks.typing,
    desktop_checks.triggers,
    speech_checks.whisper,
    desktop_checks.service,
    speech_checks.voice,
    assistant_checks.assistant,
)
_MARKS = {"ok": "✓", "warn": "!", "fail": "✗"}


def run(config: Config | None = None) -> list[Check]:
    problem = None
    if config is None:
        config, problem = settings.load()
    checks = [_settings_file(problem)] if problem else []
    for check in _CHECKS:
        checks += _surviving_errors(check, config)
    return checks


def report(as_json: bool) -> int:
    checks = run()
    if as_json:
        print(json.dumps([asdict(check) for check in checks], ensure_ascii=False, indent=2))
    else:
        print("\n".join(_described(check) for check in checks))
    return 1 if any(check.state == "fail" for check in checks) else 0


def _settings_file(problem: Problem) -> Check:
    return Check("core", tr("Settings file"), "warn" if problem.readable else "fail", problem.text)


def _surviving_errors(check: Callable[[Config], Iterator[Check]], config: Config) -> list[Check]:
    found: list[Check] = []
    try:
        found.extend(check(config))
    except Exception as error:
        found.append(Check("extra", tr("A check failed"), "warn", f"{type(error).__name__}: {error}"))
    return found


def _described(check: Check) -> str:
    line = f"{_MARKS[check.state]} {check.title}"
    if check.detail:
        line += f": {check.detail}"
    return f"{line}\n    → {check.fix}" if check.fix else line
