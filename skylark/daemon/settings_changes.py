import logging
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from skylark import config
from skylark.brand import NAME
from skylark.config import Config
from skylark.daemon.events import Events
from skylark.i18n import tr

log = logging.getLogger("skylark")


@dataclass(frozen=True)
class Reaction:
    settings: frozenset[str]
    adapt: Callable[[set[str]], None]


class SettingsChanges:
    def __init__(self, settings: Config, reactions: list[Reaction], events: Events) -> None:
        self._settings = settings
        self._reactions = reactions
        self._events = events

    def change(self, name: str, value: Any) -> None:
        try:
            config.write(name, value)
        except (OSError, ValueError) as error:
            self._notify(tr("Could not save {name}: {error}", name=name, error=error))
            return
        self.reload()

    def reload(self) -> None:
        fresh, problem = config.load()
        if problem:
            self._notify(problem.text)
            if not problem.readable:
                return
        changed = self._take_over(fresh)
        log.info("settings changed: %s", ", ".join(sorted(changed)) or "none")
        for reaction in self._reactions:
            if changed & reaction.settings:
                reaction.adapt(changed)
        self._events.changed.emit()

    def _take_over(self, fresh: Config) -> set[str]:
        before = self._settings.in_effect()
        vars(self._settings).update(vars(fresh))
        return {name for name, value in self._settings.in_effect().items() if before.get(name) != value}

    def _notify(self, text: str) -> None:
        self._events.notice.emit(f"{NAME}: {tr('settings')}", text)
