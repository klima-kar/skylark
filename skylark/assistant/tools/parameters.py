import json
import re
from abc import ABC, abstractmethod
from collections.abc import Callable, Mapping
from dataclasses import KW_ONLY, dataclass
from typing import Any, ClassVar

from skylark.assistant.tools import monitors
from skylark.assistant.tools.exchange import ToolError

Schema = dict[str, Any]
Arguments = dict[str, Any]


@dataclass(frozen=True)
class Parameter(ABC):
    json_type: ClassVar[str]

    description: str = ""
    _: KW_ONLY
    required: bool = False
    default: Any = None

    def schema(self) -> Schema:
        schema: Schema = {"type": self.json_type}
        if self.description:
            schema["description"] = self.description
        if self.default is not None:
            schema["default"] = self.default
        return schema

    def read(self, name: str, value: Any) -> Any:
        if value is not None:
            return self.accept(name, value)
        if self.required:
            raise ToolError(f"'{name}' is required")
        return self.default

    @abstractmethod
    def accept(self, name: str, value: Any) -> Any: ...


Parameters = Mapping[str, Parameter]


def object_schema(parameters: Parameters) -> Schema:
    schema: Schema = {
        "type": "object",
        "properties": {name: parameter.schema() for name, parameter in parameters.items()},
        "additionalProperties": False,
    }
    required = [name for name, parameter in parameters.items() if parameter.required]
    return {**schema, "required": required} if required else schema


def read_all(parameters: Parameters, arguments: Arguments) -> Arguments:
    return {name: parameter.read(name, arguments.get(name)) for name, parameter in parameters.items()}


class Text(Parameter):
    json_type = "string"

    def accept(self, name: str, value: Any) -> Any:
        if not isinstance(value, str):
            raise ToolError(f"'{name}' must be a string")
        text = value.strip()
        if self.required and not text:
            raise ToolError(f"'{name}' must not be empty")
        return text or self.default


class Keystrokes(Parameter):
    json_type = "string"

    def accept(self, name: str, value: Any) -> str:
        if not isinstance(value, str) or not value:
            raise ToolError(f"'{name}' must be a non-empty string")
        return value


class KeyCombination(Text):
    def accept(self, name: str, value: Any) -> str:
        combination = super().accept(name, value).lower().replace(" ", "")
        if not re.fullmatch(r"[a-z0-9]+(\+[a-z0-9]+)*", combination):
            raise ToolError(
                f"invalid key combination '{combination}': use names joined by '+', "
                "e.g. 'ctrl+l', 'enter', 'alt+f4', 'ctrl+shift+t'"
            )
        return combination


@dataclass(frozen=True)
class Choice(Text):
    _: KW_ONLY
    options: tuple[str, ...]

    def schema(self) -> Schema:
        return {**super().schema(), "enum": list(self.options)}

    def accept(self, name: str, value: Any) -> Any:
        choice = super().accept(name, value)
        if choice is not None and choice not in self.options:
            raise ToolError(f"'{name}' must be one of {', '.join(self.options)} (got '{choice}')")
        return choice


@dataclass(frozen=True)
class Monitor(Text):
    _: KW_ONLY
    besides: tuple[str, ...] = ()

    def schema(self) -> Schema:
        known = monitors.aliases()
        return {**super().schema(), "enum": [*self.besides, *known]} if known else super().schema()

    def accept(self, name: str, value: Any) -> Any:
        wanted = super().accept(name, value)
        if wanted is None or wanted in self.besides:
            return wanted
        alias = monitors.alias_of(wanted)
        if alias is None:
            possible = ", ".join((*self.besides, *monitors.aliases()))
            raise ToolError(f"'{name}' must be one of {possible} (got '{wanted}')")
        return alias


class Flag(Parameter):
    json_type = "boolean"

    def accept(self, name: str, value: Any) -> bool:
        if not isinstance(value, bool):
            raise ToolError(f"'{name}' must be true or false")
        return value


@dataclass(frozen=True)
class Number(Parameter):
    json_type = "number"

    _: KW_ONLY
    minimum: float | None = None
    maximum: float | None = None

    def schema(self) -> Schema:
        limits = {"minimum": self.minimum, "maximum": self.maximum}
        return {**super().schema(), **{name: limit for name, limit in limits.items() if limit is not None}}

    def accept(self, name: str, value: Any) -> float:
        if isinstance(value, bool) or not isinstance(value, int | float):
            raise ToolError(f"'{name}' must be a number, got {json.dumps(value)}")
        if self.minimum is not None and value < self.minimum:
            raise ToolError(f"'{name}' must be >= {self.minimum}")
        if self.maximum is not None and value > self.maximum:
            raise ToolError(f"'{name}' must be <= {self.maximum}")
        return int(value) if float(value).is_integer() else value


class WholeNumber(Number):
    json_type = "integer"

    def accept(self, name: str, value: Any) -> int:
        number = super().accept(name, value)
        if not isinstance(number, int):
            raise ToolError(f"'{name}' must be a whole number")
        return number


@dataclass(frozen=True)
class Pixel(Number):
    _: KW_ONLY
    minimum: float | None = 0

    def accept(self, name: str, value: Any) -> int:
        return round(super().accept(name, value))


class AnyObject(Parameter):
    json_type = "object"

    def accept(self, name: str, value: Any) -> Arguments:
        if not isinstance(value, dict):
            raise ToolError(f"{name} must be an object")
        return value


@dataclass(frozen=True)
class Variants(AnyObject):
    _: KW_ONLY
    key: str
    common: Parameters
    variants: Mapping[str, Parameters]
    check: Callable[[Arguments], None] = lambda _arguments: None

    def schema(self) -> Schema:
        kind = Choice(options=tuple(self.variants), required=True)
        optional = {
            name: parameter for variant in self.variants.values() for name, parameter in variant.items()
        }
        schema = object_schema({self.key: kind, **self.common, **optional})
        required = [self.key, *(name for name, parameter in self.common.items() if parameter.required)]
        return {**super().schema(), **schema, "required": required}

    def accept(self, name: str, value: Any) -> Arguments:
        fields = super().accept(name, value)
        try:
            return self._read(fields)
        except ToolError as error:
            raise ToolError(f"{name}: {error}") from None

    def _read(self, fields: Arguments) -> Arguments:
        kind = Choice(options=tuple(self.variants), required=True).read(self.key, fields.get(self.key))
        values = read_all({**self.common, **self.variants[kind]}, fields)
        given = {self.key: kind, **{name: value for name, value in values.items() if value is not None}}
        self.check(given)
        return given


@dataclass(frozen=True)
class ListOf(Parameter):
    json_type = "array"

    _: KW_ONLY
    item: Parameter
    at_most: int | None = None

    def schema(self) -> Schema:
        return {**super().schema(), "items": self.item.schema()}

    def accept(self, name: str, value: Any) -> list[Any]:
        if not isinstance(value, list):
            raise ToolError(f"'{name}' must be an array")
        if self.required and not value:
            raise ToolError(f"'{name}' must not be empty")
        if self.at_most is not None and len(value) > self.at_most:
            raise ToolError(f"'{name}' has too many items (max {self.at_most})")
        return [self.item.read(f"{name}[{index}]", item) for index, item in enumerate(value)]
