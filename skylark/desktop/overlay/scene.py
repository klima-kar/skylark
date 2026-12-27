from PyQt6.QtCore import QRectF
from PyQt6.QtGui import QPainter, QRegion

from skylark.desktop.overlay.geometry import grown, united
from skylark.desktop.overlay.item import Item
from skylark.desktop.overlay.markers import Highlight
from skylark.desktop.overlay.protocol import HUD_TAG

FADE_IN_SECONDS = 0.15
FADE_OUT_SECONDS = 0.30
PAINTED_PAST_BOUNDS = 2


class Group:
    def __init__(self, number: int, items: list[Item], tag: str, shown_at: float) -> None:
        self.number, self.items, self.tag = number, items, tag
        self.shown_at = shown_at
        self.bounds = united(item.bounds for item in items)
        self.fading_since: float | None = None
        self._opacity_before_fading = 1.0
        self._painted_opaque = False

    def opacity(self, now: float) -> float:
        opacity = _ease((now - self.shown_at) / FADE_IN_SECONDS)
        if self.fading_since is None:
            return opacity
        faded = _ease((now - self.fading_since) / FADE_OUT_SECONDS)
        return min(opacity, self._opacity_before_fading * (1 - faded))

    def fade_out(self, now: float) -> None:
        if self.fading_since is None:
            self._opacity_before_fading = self.opacity(now)
            self.fading_since = now

    def gone(self, now: float) -> bool:
        return self.fading_since is not None and now - self.fading_since >= FADE_OUT_SECONDS

    @property
    def moving(self) -> bool:
        return self._fading or any(item.animated for item in self.items)

    def changed_areas(self, now: float) -> list[QRectF]:
        if self._fading:
            self._painted_opaque = now - self.shown_at >= FADE_IN_SECONDS
            return [self.bounds]
        return [item.animated_bounds for item in self.items if item.animated]

    @property
    def _fading(self) -> bool:
        return self.fading_since is not None or not self._painted_opaque


class Scene:
    def __init__(self) -> None:
        self._groups: list[Group] = []
        self.hud_hidden = False

    @property
    def moving(self) -> bool:
        return any(group.moving for group in self._groups)

    @property
    def hud_areas(self) -> list[QRectF]:
        return [group.bounds for group in self._groups if group.tag == HUD_TAG]

    def visible_on(self, screen: QRectF) -> bool:
        return any(group.bounds.intersects(screen) for group in self._shown_groups())

    def add(self, group: Group) -> None:
        self._groups.append(group)

    def take_over_tag(self, group: Group) -> list[QRectF]:
        replaced = [old for old in self._groups if old.tag == group.tag]
        for old in replaced:
            if old.fading_since is None:
                group.shown_at = old.shown_at
            self._groups.remove(old)
        return [old.bounds for old in replaced]

    def fade_out(self, now: float, tag: str = "") -> None:
        for group in self._groups:
            if group.tag == tag or (not tag and group.tag != HUD_TAG):
                group.fade_out(now)

    def expire(self, number: int, now: float) -> None:
        for group in self._groups:
            if group.number == number:
                group.fade_out(now)

    def advance(self, now: float) -> list[QRectF]:
        gone = [group for group in self._groups if group.gone(now)]
        self._groups = [group for group in self._groups if group not in gone]
        changed = [area for group in self._groups for area in group.changed_areas(now)]
        return [group.bounds for group in gone] + changed

    def paint(self, painter: QPainter, screen: QRectF, now: float, dirty: QRegion) -> None:
        groups = [group for group in self._shown_groups() if group.bounds.intersects(screen)]
        highlight = self._newest_highlight()
        for group in groups:
            if highlight in group.items:
                _paint(painter, group, [highlight], screen, now)
        for group in groups:
            others = [
                item for item in group.items if not isinstance(item, Highlight) and _reaches(item, dirty)
            ]
            _paint(painter, group, others, screen, now)

    def _shown_groups(self) -> list[Group]:
        return [group for group in self._groups if not (self.hud_hidden and group.tag == HUD_TAG)]

    def _newest_highlight(self) -> Highlight | None:
        steady_last = sorted(self._groups, key=lambda group: group.fading_since is None)
        highlights = [item for group in steady_last for item in group.items if isinstance(item, Highlight)]
        return highlights[-1] if highlights else None


def _paint(painter: QPainter, group: Group, items: list[Item], screen: QRectF, now: float) -> None:
    painter.setOpacity(group.opacity(now))
    for item in items:
        if item.bounds.intersects(screen):
            painter.save()
            item.paint(painter, screen, now - group.shown_at)
            painter.restore()


def _reaches(item: Item, dirty: QRegion) -> bool:
    return dirty.intersects(grown(item.bounds, PAINTED_PAST_BOUNDS).toAlignedRect())


def _ease(progress: float) -> float:
    progress = min(1.0, max(0.0, progress))
    return progress * progress * (3 - 2 * progress)
