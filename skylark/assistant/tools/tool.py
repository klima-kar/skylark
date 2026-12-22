from collections.abc import Callable
from dataclasses import dataclass
from enum import Enum
from typing import Any

from skylark.assistant.tools.exchange import Content, ToolError, as_text
from skylark.assistant.tools.parameters import Arguments, Parameter, Parameters, object_schema, read_all


class Effect(Enum):
    ONLY_READS = "readOnlyHint", True
    CAN_BE_UNDONE = "destructiveHint", False
    MAY_BE_FINAL = "destructiveHint", True


@dataclass(frozen=True)
class Tool:
    name: str
    title: str
    description: str
    effect: Effect
    parameters: Parameters
    run: Callable[..., str | Content]

    def definition(self) -> dict[str, Any]:
        hint, value = self.effect.value
        return {
            "name": self.name,
            "description": self.description,
            "inputSchema": object_schema(self.parameters),
            "annotations": {"title": self.title, hint: value},
        }

    def call(self, arguments: Arguments) -> Content:
        unknown = sorted(arguments.keys() - self.parameters.keys())
        if unknown:
            allowed = ", ".join(self.parameters) or "none"
            raise ToolError(f"unknown argument(s): {', '.join(unknown)}; allowed: {allowed}")
        outcome = self.run(**read_all(self.parameters, arguments))
        return [as_text(outcome)] if isinstance(outcome, str) else outcome


def tool(
    title: str, description: str, effect: Effect, /, **parameters: Parameter
) -> Callable[[Callable[..., str | Content]], Tool]:
    def declare(run: Callable[..., str | Content]) -> Tool:
        return Tool(run.__name__, title, description, effect, parameters, run)

    return declare
