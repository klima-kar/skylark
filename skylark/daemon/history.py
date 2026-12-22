import contextlib
import json
import logging
from typing import Any

from skylark import paths
from skylark.daemon.session import Session

KEPT_ENTRIES = 50

log = logging.getLogger("skylark")


class History:
    def __init__(self) -> None:
        self.last: dict[str, Any] | None = None
        self.entries = _load()

    def record(self, session: Session) -> None:
        self.last = session.summary()
        log.info("result %s", self.last)
        if session.text:
            self.entries = [*self.entries, {"t": session.started_at, **self.last}][-KEPT_ENTRIES:]
            self._save()

    def _save(self) -> None:
        lines = [json.dumps(entry, ensure_ascii=False) + "\n" for entry in self.entries]
        with contextlib.suppress(OSError):
            paths.HISTORY_FILE.parent.mkdir(parents=True, exist_ok=True)
            paths.HISTORY_FILE.write_text("".join(lines), encoding="utf-8")


def _load() -> list[dict[str, Any]]:
    try:
        lines = paths.HISTORY_FILE.read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    entries = []
    for line in lines[-KEPT_ENTRIES:]:
        with contextlib.suppress(ValueError):
            entries.append(json.loads(line))
    return entries
