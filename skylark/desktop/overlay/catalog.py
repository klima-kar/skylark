from typing import Any

from skylark.desktop.overlay.drawing import Drawing
from skylark.desktop.overlay.fields import Fields, RequestError
from skylark.desktop.overlay.geometry import Screens
from skylark.desktop.overlay.item import Item
from skylark.desktop.overlay.markers import Arrow, Box, Circle, Cursor, Highlight
from skylark.desktop.overlay.panels import Speech, Status, Tags

MAX_ITEMS = 64

ITEM_TYPES: dict[str, type[Item]] = {
    "text": Speech,
    "circle": Circle,
    "box": Box,
    "arrow": Arrow,
    "highlight": Highlight,
    "svg": Drawing,
    "cursor": Cursor,
    "status": Status,
    "tags": Tags,
}


def create_items(descriptions: Any, screens: Screens) -> list[Item]:
    if not isinstance(descriptions, list) or not descriptions:
        raise RequestError("'items' must be a non-empty list")
    if len(descriptions) > MAX_ITEMS:
        raise RequestError(f"too many items (max {MAX_ITEMS})")
    return [_create(index, description, screens) for index, description in enumerate(descriptions)]


def _create(index: int, description: Any, screens: Screens) -> Item:
    if not isinstance(description, dict):
        raise RequestError(f"item {index}: must be an object")
    kind = description.get("type")
    if kind not in ITEM_TYPES:
        raise RequestError(f"item {index}: unknown type {kind!r}")
    try:
        return ITEM_TYPES[kind](Fields(description), screens)
    except RequestError as error:
        raise RequestError(f"item {index}: {error}") from None
