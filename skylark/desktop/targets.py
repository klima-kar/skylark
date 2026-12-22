from skylark.desktop.accessibility import Control
from skylark.desktop.errors import Refused
from skylark.desktop.geometry import center, contains
from skylark.i18n import tr
from skylark.matching import score, words

POOR_MATCH = 0.6
GOOD_ENOUGH = 0.55
SURE = 0.75
EQUALLY_GOOD = 0.05
FIELD_KINDS = ("field", "edit", "input")
ROWS = ("list item", "tree item", "table cell")
LINE_HEIGHT = 24

Rated = list[tuple[float, Control]]


def name_score(query: str, name: str) -> float:
    asked, given = words(query), words(name)
    if not asked or not given:
        return 0.0
    if asked == given:
        return 1.0
    likeness = score(query, name)
    if likeness < POOR_MATCH:
        return 0.0
    asked_share_of_the_name = min(1.0, len(asked) / len(given))
    return 0.95 * likeness * (0.7 + 0.3 * asked_share_of_the_name)


def rated(query: str, controls: list[Control]) -> Rated:
    scores = [(name_score(query, control["name"]), control) for control in controls]
    return sorted(scores, key=lambda match: -match[0])


def candidates(name: str, controls: list[Control]) -> list[Control]:
    good = [match for match in rated(name, controls) if match[0] >= GOOD_ENOUGH]
    if not good:
        return []
    best_score = good[0][0]
    equal = [control for score, control in good if best_score - score < EQUALLY_GOOD]
    unsure = len(equal) == 1 and best_score < SURE
    return [control for _, control in good] if unsure else equal


def nth_of(controls: list[Control], number: int) -> Control:
    if number > len(controls):
        raise Refused(f"only {len(controls)} match")
    return controls[number - 1]


def of_kind(controls: list[Control], role: str | None) -> list[Control]:
    kind = (role or "").lower()
    if not kind:
        return controls
    return [
        control
        for control in controls
        if kind in control["role"] or (kind in FIELD_KINDS and _is_field(control))
    ]


def without_repeats(controls: list[Control]) -> list[Control]:
    distinct: list[Control] = []
    for control in controls:
        if not any(_same_thing(control, other) for other in distinct):
            distinct.append(control)
    return distinct


def without_rows_that_have_a_button(controls: list[Control]) -> list[Control]:
    return [control for control in controls if not _is_row_with_a_button(control, controls)]


def in_reading_order(controls: list[Control]) -> list[Control]:
    def line_then_column(control: Control) -> tuple[int, float]:
        _, middle = center(control)
        return round(middle / LINE_HEIGHT), control["x"]

    return sorted(controls, key=line_then_column)


def not_found(name: str, title: str, controls: list[Control]) -> Refused:
    some = ", ".join(f"“{control['name'][:40]}”" for control in controls[:25] if control["name"])
    text = tr(
        "{window} has no “{name}”. Among others it has: {names}",
        window=title[:60],
        name=name,
        names=some or "–",
    )
    return Refused(text)


def _is_field(control: Control) -> bool:
    return bool(control.get("edit")) or control["role"] == "combo box"


def _same_thing(one: Control, other: Control) -> bool:
    if one["name"] != other["name"]:
        return False
    return contains(one, *center(other)) or contains(other, *center(one))


def _is_row_with_a_button(row: Control, controls: list[Control]) -> bool:
    return row["role"] in ROWS and any(_starts(control, row) for control in controls if control is not row)


def _starts(control: Control, row: Control) -> bool:
    from_the_left, from_the_top = control["x"] - row["x"], control["y"] - row["y"]
    return 0 <= from_the_left < 30 and 0 <= from_the_top < 20 and control["w"] < row["w"]
