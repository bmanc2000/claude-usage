"""Dials: 104 px wide, limits and today as rings on round glass. Sizes are those of ``make.dials`` in the mockup."""

from typing import TYPE_CHECKING

from claude_usage.models import Usage
from claude_usage.ui.designs import parts
from claude_usage.ui.designs.base import Arc, Drawing, Layout, Shape, Text, separate_panes
from claude_usage.ui.state import Measure

if TYPE_CHECKING:
    from collections.abc import Sequence

    from claude_usage.models import Split
    from claude_usage.ui.state import StripState
    from claude_usage.view_model import LimitRow, WidgetView

_SIZE, _CENTER = 96, 48
_PADDING = 4
_RING, _RING_WIDTH = 43, 6
_CHART_RADIUS = 14  # corners of the glass around the chart
_CHART_SIDE, _CHART_WIDTH = 4, 88
_GAP, _LEAST = 4, 2  # degrees between the parts of a ring, and of the smallest part


class Dials:
    thickness = _SIZE + 2 * _PADDING

    def gadgets(self, view: WidgetView, state: StripState) -> Sequence[str]:
        return (*(row.key for row in view.limits), "today", "days")

    def draw(self, gadget: str, vertical: bool, view: WidgetView, state: StripState) -> Drawing | None:
        """The rings are the same upright and flat."""
        if gadget == "today":
            return Drawing(_SIZE, _SIZE, tuple(_today(view.today)))
        if gadget == "days":
            return _days(view, state, 86 if vertical else _SIZE)
        row = next((r for r in view.limits if r.key == gadget), None)
        return None if row is None else Drawing(_SIZE, _SIZE, tuple(_limit(row, view)))

    def arrange(self, drawings: Sequence[tuple[str, Drawing]], vertical: bool) -> Layout:
        def radius(gadget: str) -> float:
            return _CHART_RADIUS if gadget == "days" else self.thickness / 2

        return separate_panes(drawings, vertical, _PADDING, radius)

    def chart_days(self, state: StripState) -> int:
        return state.range_days


def _arc(start: float, end: float, color: str, rounded: bool = True) -> Arc:
    return Arc(_CENTER, _CENTER, _RING, round(start, 1), round(end, 1), color, _RING_WIDTH, rounded)


def _centered(y: float, text: str, color: str = "ink", size: int = 11, weight: int = 400) -> Text:
    return Text(_CENTER, y, text, color, size, weight, "center")


# --- limits -----------------------------------------------------------------------------------


def _limit(row: LimitRow, view: WidgetView) -> list[Shape]:
    shapes: list[Shape] = [_arc(0, 360, "track", rounded=False)]
    name = "5-hour" if row.key == "five_hour" else parts.limit_name(row)
    reset = parts.fitting(parts.short_resets(row, view.now), 58, 10)
    y = 58
    if row.used_pct is None:
        y = 49  # without a percentage above it
    else:
        end = 360 * min(row.used_pct / 100, 1)
        if end >= 0.5:
            shapes.append(_arc(0, end, parts.LIMIT_COLORS[row.color]))
        shapes.append(_centered(44, parts.limit_percent(row), "dim" if row.state == "stale" else "ink", 18, 600))
    shapes.append(_centered(y, parts.shortened(name, 68), "dim"))
    if reset:
        shapes.append(_centered(y + 13, reset, "dim", 10))
    if parts.is_dated(row, view):
        shapes.append(parts.stale_dot(_CENTER, 81))
    return shapes


# --- tokens -----------------------------------------------------------------------------------


def _today(usage: Usage) -> list[Shape]:
    write, read = (f" {parts.short_tokens(n)}" for n in (usage.tokens.cache_write, usage.tokens.cache_read))
    return [
        *_split_ring(usage.cost),
        _centered(28, "Today", "dim", 10),
        _centered(46, parts.short_cost(usage), size=18, weight=600),
        Text(_CENTER, 61, write, align="center", lead="W", lead_color=parts.WRITE),
        Text(_CENTER, 74, read, align="center", lead="R", lead_color=parts.READ),
    ]


def _split_ring(split: Split) -> list[Shape]:
    """A ring divided among new tokens, cache writes and cache reads by their share, clockwise from the top."""
    amounts = [(split.new, parts.NEW), (split.cache_write, parts.WRITE), (split.cache_read, parts.READ)]
    amounts = [(amount, color) for amount, color in amounts if amount > 0]
    if len(amounts) < 2:
        return [_arc(0, 360, amounts[0][1] if amounts else "track", rounded=False)]
    # Every part has a least size, so that it can be seen; what is left is shared.
    room = 360 - (_GAP + _LEAST) * len(amounts)
    whole = sum(amount for amount, _ in amounts)
    shapes: list[Shape] = []
    at = _GAP / 2
    for amount, color in amounts:
        end = at + _LEAST + room * amount / whole
        shapes.append(_arc(at, end, color, rounded=False))
        at = end + _GAP
    return shapes


def _days(view: WidgetView, state: StripState, height: float) -> Drawing:
    days = view.usage_days[-state.range_days :]
    usage = sum((d.usage for d in days), Usage())
    total = parts.short_cost(usage) if state.measure is Measure.COST else parts.short_tokens(usage.total_tokens)
    right = _CHART_SIDE + _CHART_WIDTH
    chart, zones = parts.narrow_day_chart(days, state.measure, _CHART_SIDE, 24, _CHART_WIDTH, height - 31)
    head = (Text(_CHART_SIDE, 16, f"{state.range_days} days", "dim"), Text(right, 16, total, weight=600, align="right"))
    return Drawing(_SIZE, height, (*head, *chart), zones)
