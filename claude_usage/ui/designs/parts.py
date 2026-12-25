"""Parts that more than one design uses: names and colors, texts that fit, the split bar and the chart of days."""

from dataclasses import replace
from datetime import timedelta
from typing import TYPE_CHECKING

from claude_usage.ui.designs.base import Box, Circle, Shape, Text, Zone
from claude_usage.ui.state import Measure
from claude_usage.ui.theme import text_width
from claude_usage.view_model import WEEKDAYS, format_known_cost, format_tokens

if TYPE_CHECKING:
    from collections.abc import Sequence
    from datetime import datetime, tzinfo

    from claude_usage.models import DayUsage, Split, Usage
    from claude_usage.view_model import LimitRow, WidgetView

NEW, WRITE, READ, UNTYPED = "load", "out", "in", "dim"  # colors of the token types
LIMIT_COLORS = {"ok": "load", "warn": "warn", "bad": "hot"}  # by ``LimitRow.color``
_SHORT_NAMES = {"five_hour": "5h", "seven_day": "Week"}
_GAP = 2.5  # least room between two texts on a line
_MOST_COST = 9_999.5  # from here on ``format_cost`` is compact by itself


# --- texts ------------------------------------------------------------------------------------


def limit_name(row: LimitRow) -> str:
    """``5h``, ``Week``, or the model family of a weekly limit."""
    return _SHORT_NAMES.get(row.key) or row.short_label.removeprefix("Weekly · ")


def limit_percent(row: LimitRow) -> str:
    return "" if row.used_pct is None else f"{row.used_pct:.0f}%"


def is_dated(row: LimitRow, view: WidgetView) -> bool:
    """Whether the limit needs the amber dot: its number is old, or could not be renewed."""
    return row.state == "stale" or view.refresh_error is not None


def short_resets(row: LimitRow, now: datetime, tz: tzinfo | None = None) -> tuple[str, ...]:
    """When a limit resets, in a few characters. Several ways to say it, from longest to shortest."""
    if row.state == "empty":
        return ("no data",)
    if row.state == "reset":
        return ("waiting",)
    if row.resets_at is None:
        return ("",)
    left = row.resets_at - now
    if left < timedelta(hours=24):
        hours, minutes = divmod(max(int(left.total_seconds()), 0) // 60, 60)
        return (f"{hours}h {minutes}m" if hours else f"{minutes}m",)
    local = row.resets_at.astimezone(tz)
    day, half = WEEKDAYS[local.weekday()], "AM" if local.hour < 12 else "PM"
    at = f"{local.hour % 12 or 12}" + (f":{local.minute:02d}" if local.minute else "")
    return f"{day} {at} {half}", f"{day} {at}{half[0].lower()}", day


def short_tokens(n: float) -> str:
    """At most four characters and the unit: as ``format_tokens``, but without decimals from 100 on."""
    text = format_tokens(int(n))
    if len(text) < 6:
        return text
    unit = text[-1]
    whole = round(n / {"K": 1e3, "M": 1e6, "B": 1e9}[unit])
    return f"{whole}{unit}" if whole < 1000 or unit == "B" else {"K": "1.0M", "M": "1.0B"}[unit]


def short_cost(usage: Usage) -> str:
    """At most ``$9,999`` or ``$99.9K``; a dash if there are tokens and none of them has a known price."""
    dollars = usage.cost.total
    return format_known_cost(usage) if dollars < _MOST_COST else f"${short_tokens(dollars)}"


def fitting(texts: Sequence[str], width: float, size: int = 11, weight: int = 400) -> str:
    """The first of ``texts`` that fits, or the last one cut short."""
    found = next((t for t in texts if text_width(t, size, weight) <= width), None)
    return shortened(texts[-1], width, size, weight) if found is None else found


def shortened(text: str, width: float, size: int = 11, weight: int = 400) -> str:
    if text_width(text, size, weight) <= width:
        return text
    while text and text_width(f"{text}…", size, weight) > width:
        text = text[:-1].rstrip()
    return f"{text}…" if text else ""


def head_line(width: float, labels: Sequence[str], value: str, y: float = 10, value_color: str = "ink") -> list[Shape]:
    """A dim label on the left and a semibold value on the right.

    If they are too long together both get smaller, then the next of ``labels`` is used, then the label is cut.
    """
    for label, size in ((labels[0], 11), *((label, 10) for label in labels)):
        room = width - (text_width(value, size, 600) + _GAP if value else 0)
        if text_width(label, size) <= room:
            break
    shapes: list[Shape] = [Text(0, y, shortened(label, room, size), "dim", size)]
    if value:
        shapes.append(Text(width, y, value, value_color, size, 600, "right"))
    return shapes


# --- pictures ---------------------------------------------------------------------------------


def stale_dot(x: float, y: float) -> Circle:
    return Circle(x, y, 3, "warn")


def split_bar(split: Split, x: float, y: float, width: float, height: float, untyped: float = 0) -> list[Shape]:
    """One bar divided among new tokens, cache writes and cache reads by their share, with gaps between the parts."""
    parts = [(split.new, NEW), (split.cache_write, WRITE), (split.cache_read, READ), (untyped, UNTYPED)]
    parts = [(amount, color) for amount, color in parts if amount > 0]
    if not parts:
        return [Box(x, y, width, height, "track", 1, 1)]
    gap, least = 2, 1
    # Every part is at least a pixel wide; what is left is shared.
    room = width - gap * (len(parts) - 1) - least * len(parts)
    whole = sum(amount for amount, _ in parts)
    shapes: list[Shape] = []
    for amount, color in parts:
        part = least + room * amount / whole
        shapes.append(Box(round(x, 2), y, round(part, 2), height, color, 1, 1))
        x += part + gap
    return shapes


def day_chart(
    days: Sequence[DayUsage], measure: Measure, x: float, y: float, width: float, height: float
) -> tuple[list[Shape], tuple[Zone, ...]]:
    """A bar per day, stacked by token type from the bottom, and a zone for each with its ISO date as key.

    Tokens of unknown type are dim, and have no cost.
    """
    shapes: list[Shape] = [Box(x, y + height, width, 1, "track")]
    if not days:
        return shapes, ()
    stacks = [_stack(d.usage, measure) for d in days]
    top = max(sum(amount for amount, _ in stack) for stack in stacks)
    # The first bar begins and the last one ends at the sides, so there is one gap less than there are bars.
    pitch = width / len(days)
    gap = 2.5 if pitch > 7 else 1.2
    pitch = (width + gap) / len(days)
    thick = max(pitch - gap, 1)
    line = 1 if height > 60 else 0.5  # between the parts of a bar
    zones = []
    for i, (day, stack) in enumerate(zip(days, stacks, strict=True)):
        left, base = x + i * pitch, y + height
        for amount, color in stack:
            tall = height * amount / top if top else 0
            if tall < 0.15:
                continue
            base -= tall
            shapes.append(
                Box(round(left, 2), round(base, 2), round(thick, 2), round(max(tall - line, 0.6), 2), color, 1, 0.5)
            )
        start, end = max(left - gap / 2, x), min(left + pitch - gap / 2, x + width)
        zones.append(Zone(start, y, end - start, height + 1, day.day.isoformat()))
    return shapes, tuple(zones)


def narrow_day_chart(
    days: Sequence[DayUsage], measure: Measure, x: float, y: float, width: float, height: float
) -> tuple[list[Shape], tuple[Zone, ...]]:
    """As ``day_chart``, but with bars side by side where there is no room for gaps, so that they end at ``width``."""
    shapes, zones = day_chart(days, measure, x, y, width, height)
    gap = 1.2  # of ``day_chart`` between thin bars
    if not days or (width + gap) / len(days) - gap >= 1:
        return shapes, zones
    pitch, shrink = width / len(days), width / (width + gap)
    line, *bars = shapes
    bars = [replace(b, x=round(x + (b.x - x) * shrink, 2), width=round(pitch, 2)) for b in bars]
    zones = tuple(replace(z, x=x + i * pitch, width=pitch) for i, z in enumerate(zones))
    return [line, *bars], zones


def _stack(usage: Usage, measure: Measure) -> list[tuple[float, str]]:
    split = usage.cost if measure is Measure.COST else usage.tokens
    parts = [(split.new, NEW), (split.cache_write, WRITE), (split.cache_read, READ)]
    return parts if measure is Measure.COST else [*parts, (usage.untyped_tokens, UNTYPED)]
