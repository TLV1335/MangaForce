"""Deterministic page templates: slot rectangles in reading order.

Slots are fractions of the usable page area. Multi-column templates list
slots right-to-left for RTL reading (manga default) and left-to-right for
LTR, so panel index 0 is always the first panel a reader sees.
"""

from __future__ import annotations

from mangaforce_core.models import ValidationError

Rect = tuple[float, float, float, float]  # x, y, width, height as fractions

# Visual slot positions, left-to-right, top-to-bottom.
_VISUAL_SLOTS: dict[str, tuple[Rect, ...]] = {
    "splash1": ((0.0, 0.0, 1.0, 1.0),),
    "rows2": ((0.0, 0.0, 1.0, 0.5), (0.0, 0.5, 1.0, 0.5)),
    "rows3": (
        (0.0, 0.0, 1.0, 1 / 3),
        (0.0, 1 / 3, 1.0, 1 / 3),
        (0.0, 2 / 3, 1.0, 1 / 3),
    ),
    "grid4": (
        (0.0, 0.0, 0.5, 0.5),
        (0.5, 0.0, 0.5, 0.5),
        (0.0, 0.5, 0.5, 0.5),
        (0.5, 0.5, 0.5, 0.5),
    ),
    "hero3": (
        (0.0, 0.0, 1.0, 0.55),
        (0.0, 0.55, 0.5, 0.45),
        (0.5, 0.55, 0.5, 0.45),
    ),
}

TEMPLATE_NAMES = tuple(_VISUAL_SLOTS)


def slots_for(template: str, reading_direction: str = "rtl") -> tuple[Rect, ...]:
    """Return slot rectangles ordered by reading order for ``template``."""
    if template not in _VISUAL_SLOTS:
        raise ValidationError(
            f"unknown template {template!r}; known templates: {', '.join(TEMPLATE_NAMES)}"
        )
    slots = _VISUAL_SLOTS[template]
    if reading_direction == "ltr":
        return slots
    # RTL: within each row (same y), read the rightmost slot first.
    rows: dict[float, list[Rect]] = {}
    for slot in slots:
        rows.setdefault(round(slot[1], 6), []).append(slot)
    ordered: list[Rect] = []
    for y in sorted(rows):
        ordered.extend(sorted(rows[y], key=lambda slot: slot[0], reverse=True))
    return tuple(ordered)


def panel_count(template: str) -> int:
    if template not in _VISUAL_SLOTS:
        raise ValidationError(
            f"unknown template {template!r}; known templates: {', '.join(TEMPLATE_NAMES)}"
        )
    return len(_VISUAL_SLOTS[template])
