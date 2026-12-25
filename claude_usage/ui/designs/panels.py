"""Panels: 136 px wide, every gadget on a pane of its own. Sizes are those of ``make.panels`` in the mockup."""

from typing import TYPE_CHECKING

from claude_usage.models import Usage
from claude_usage.ui.designs import parts
from claude_usage.ui.designs.base import Box, Drawing, Layout, Shape, Text, bar, separate_panes
from claude_usage.ui.state import Measure
from claude_usage.view_model import UNKNOWN, format_cost, format_old, format_reset

if TYPE_CHECKING:
    from collections.abc import Sequence

    from claude_usage.ui.state import StripState
    from claude_usage.view_model import LimitRow, WidgetView

_WIDTH = 120
_FLAT = 86  # height of every gadget when the strip lies flat
_PADDING, _RADIUS = 8, 8
_DOT_ROOM = 10  # that the dot of a stale limit takes from the text before it
_TOKENS_RIGHT = 76  # right side of the token counts
_MOST_COST = 9_999.5  # from here on a cost needs fewer digits to fit


class Panels:
    thickness = _WIDTH + 2 * _PADDING

    def gadgets(self, view: WidgetView, state: StripState) -> Sequence[str]:
        return (*(row.key for row in view.limits), "today", "days")

    def draw(self, gadget: str, vertical: bool, view: WidgetView, state: StripState) -> Drawing | None:
        if gadget == "today":
            return _today(view.today, vertical)
        if gadget == "days":
            return _days(view, state)
        row = next((r for r in view.limits if r.key == gadget), None)
        return None if row is None else (_limit if vertical else _limit_flat)(row, view)

    def arrange(self, drawings: Sequence[tuple[str, Drawing]], vertical: bool) -> Layout:
        return separate_panes(drawings, vertical, _PADDING, lambda _gadget: _RADIUS)

    def chart_days(self, state: StripState) -> int:
        return state.range_days


# --- limits -----------------------------------------------------------------------------------


def _limit(row: LimitRow, view: WidgetView) -> Drawing:
    labels = (row.short_label, parts.limit_name(row))
    shapes = [
        *parts.head_line(_WIDTH, labels, parts.limit_percent(row), value_color=_percent_color(row)),
        *_limit_bar(row, 17),
        *_note(row, view, 36),
    ]
    return Drawing(_WIDTH, 38, tuple(shapes))


def _limit_flat(row: LimitRow, view: WidgetView) -> Drawing:
    """There is more height, so the percentage is large."""
    shapes = [
        *parts.head_line(_WIDTH, (row.short_label, parts.limit_name(row)), ""),
        Text(0, 46, parts.limit_percent(row) or UNKNOWN, _percent_color(row), 28, 600),
        *_limit_bar(row, 58),
        *_note(row, view, 81),
    ]
    return Drawing(_WIDTH, _FLAT, tuple(shapes))


def _percent_color(row: LimitRow) -> str:
    return "ink" if row.state == "fresh" else "dim"


def _limit_bar(row: LimitRow, y: float) -> list[Shape]:
    share = None if row.used_pct is None else row.used_pct / 100
    return bar(0, y, _WIDTH, 5, share, parts.LIMIT_COLORS[row.color])


def _note(row: LimitRow, view: WidgetView, y: float) -> list[Shape]:
    """When the limit resets, or how old its number is, with a dot if that needs attention."""
    dated = parts.is_dated(row, view)
    text = parts.shortened(_note_text(row, view), _WIDTH - (_DOT_ROOM if dated else 0), 10)
    shapes: list[Shape] = [Text(0, y, text, "dim", 10)] if text else []
    if dated:
        shapes.append(parts.stale_dot(_WIDTH - 4, y - 3.5))
    return shapes


def _note_text(row: LimitRow, view: WidgetView) -> str:
    if row.state == "empty":
        return "No data yet"
    if row.state == "stale" and row.captured_at is not None:
        return format_old((view.now - row.captured_at).total_seconds())
    if row.resets_at is None:
        return ""
    if row.state == "reset" or row.resets_at <= view.now:
        return "Waiting for new data"
    return format_reset(row.resets_at, view.now, None).partition(" · ")[0]


# --- tokens -----------------------------------------------------------------------------------


def _today(usage: Usage, vertical: bool) -> Drawing:
    height, first, pitch = (76, 39, 17) if vertical else (_FLAT, 42, 19.5)
    shapes = [
        *parts.head_line(_WIDTH, ("Today",), parts.short_cost(usage)),
        *parts.split_bar(usage.cost, 0, 17, _WIDTH, 5),
    ]
    tokens, cost = usage.tokens, usage.cost
    rows = (
        ("New", parts.NEW, tokens.new, cost.new),
        ("Write", parts.WRITE, tokens.cache_write, cost.cache_write),
        ("Read", parts.READ, tokens.cache_read, cost.cache_read),
    )
    for i, (name, color, amount, dollars) in enumerate(rows):
        y = first + i * pitch
        shapes += [
            Box(0, y - 8, 3, 9, color, 1, 1),
            Text(8, y, name),
            Text(_TOKENS_RIGHT, y, parts.short_tokens(amount), align="right"),
            Text(_WIDTH, y, _type_cost(amount, dollars), weight=600, align="right"),
        ]
    return Drawing(_WIDTH, height, tuple(shapes))


def _type_cost(tokens: float, dollars: float) -> str:
    """The cost of one token type; a dash if there are tokens and none of them has a known price."""
    if tokens and not dollars:
        return UNKNOWN
    return format_cost(dollars) if dollars < _MOST_COST else f"${parts.short_tokens(dollars)}"


def _days(view: WidgetView, state: StripState) -> Drawing:
    days = view.usage_days[-state.range_days :]
    usage = sum((d.usage for d in days), Usage())
    total = parts.short_cost(usage) if state.measure is Measure.COST else parts.short_tokens(usage.total_tokens)
    chart, zones = parts.narrow_day_chart(days, state.measure, 0, 18, _WIDTH, 66)
    head = parts.head_line(_WIDTH, (f"{state.range_days} days",), total)
    return Drawing(_WIDTH, _FLAT, (*head, *chart), zones)
