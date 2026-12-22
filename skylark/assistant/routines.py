import json
from pathlib import Path
from typing import Any

Step = dict[str, Any]


class Routines:
    def __init__(self, path: Path) -> None:
        self.path = path

    def all(self) -> dict[str, list[Step]]:
        try:
            stored = json.loads(self.path.read_text(encoding="utf-8"))
            return {str(name): list(steps) for name, steps in stored.items()}
        except (OSError, ValueError, AttributeError, TypeError):
            return {}

    def find(self, name: str) -> str | None:
        wanted = name.strip().lower()
        return next((known for known in self.all() if known.lower() == wanted), None)

    def save(self, name: str, steps: list[Step]) -> bool:
        replaced = self.find(name)
        self._write({**self._without(replaced), name.strip(): steps})
        return replaced is not None

    def delete(self, name: str) -> bool:
        known = self.find(name)
        if known is None:
            return False
        self._write(self._without(known))
        return True

    def _without(self, name: str | None) -> dict[str, list[Step]]:
        return {known: steps for known, steps in self.all().items() if known != name}

    def _write(self, routines: dict[str, list[Step]]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(routines, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
