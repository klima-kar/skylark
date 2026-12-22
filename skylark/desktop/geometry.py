from typing import TypedDict


class Box(TypedDict):
    x: float
    y: float
    w: float
    h: float


def center(box: Box) -> tuple[float, float]:
    return box["x"] + box["w"] / 2, box["y"] + box["h"] / 2


def contains(box: Box, x: float, y: float) -> bool:
    return box["x"] <= x < box["x"] + box["w"] and box["y"] <= y < box["y"] + box["h"]


def area(box: Box) -> float:
    return box["w"] * box["h"]
