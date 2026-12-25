"""Sliver: 64 px wide, everything on one long pane. Sizes are those of ``make.sliver`` in the mockup."""

from typing import TYPE_CHECKING

from claude_usage.models import Usage
from claude_usage.ui.designs import parts
from claude_usage.ui.designs.base import Drawing, Layout, Place, Shape, Text, bar
from claude_usage.ui.state import Measure
from claude_usage.win32.glass import Shape as Pane

if TYPE_CHECKING:
    from collections.abc import Sequence

    from claude_usage.ui.state import StripState
    from claude_usage.view_model import LimitRow, WidgetView

_RADIUS = 10
_SIDE = 6  # between the gadgets and the long sides
_INNER = 52
_DAYS = 14
_LIMIT_WIDTH, _TODAY_WIDTH, _DAYS_WIDTH = 72, 124, 100  # when flat
_DOT_ROOM = 8  # that the dot of a stale limit takes from the text before it: 6 px and a gap of 2


class Sliver:
    thickness = 64

    def gadgets(self, view: WidgetView, state: StripState) -> Sequence[str]:
        return (*(row.key for row in view.limits), "today", "days")

    def draw(self, gadget: str, vertical: bool, view: WidgetView, state: StripState) -> Drawing | None:
        if gadget == "today":
            return (_today if vertical else _today_flat)(view.today)
        if gadget == "days":
            return _days(view, state.measure, vertical)
        row = next((r for r in view.limits if r.key == gadget), None)
        return None if row is None else (_limit if vertical else _limit_flat)(row, view)

    def arrange(self, drawings: Sequence[tuple[str, Drawing]], vertical: bool) -> Layout:
        end, gap = (8, 13) if vertical else (10, 18)
        at = end
        places = []
        for gadget, d in drawings:
            x, y = (_SIDE, at) if vertical else (at, _SIDE)
            places.append(Place(gadget, x, y, d.width, d.height))
            at += (d.height if vertical else d.width) + gap
        length = at - gap + end if places else 2 * end
        width, height = (self.thickness, length) if vertical else (length, self.thickness)
        return Layout(width, height, tuple(places), (Pane(0, 0, width, height, _RADIUS),))

    def chart_days(self, state: StripState) -> int:
        return _DAYS


# --- limits -----------------------------------------------------------------------------------


def _limit_head(row: LimitRow, width: float) -> list[Shape]:
    color = "dim" if row.state == "stale" else "ink"
    share = None if row.used_pct is None else row.used_pct / 100
    return [
        *parts.head_line(width, (parts.limit_name(row),), parts.limit_percent(row), value_color=color),
        *bar(0, 16, width, 5, share, parts.LIMIT_COLORS[row.color]),
    ]


def _limit(row: LimitRow, view: WidgetView) -> Drawing:
    dated = parts.is_dated(row, view)
    reset = parts.fitting(parts.short_resets(row, view.now), _INNER - (_DOT_ROOM if dated else 0), 10)
    shapes = [*_limit_head(row, _INNER), Text(0, 35, reset, "dim", 10)]
    if dated:
        shapes.append(parts.stale_dot(_INNER - 3, 31.5))
    return Drawing(_INNER, 37, tuple(shapes))


def _limit_flat(row: LimitRow, view: WidgetView) -> Drawing:
    dated = parts.is_dated(row, view)
    reset = parts.fitting(parts.short_resets(row, view.now), _LIMIT_WIDTH - (_DOT_ROOM if dated else 0), 10)
    shapes = _limit_head(row, _LIMIT_WIDTH)
    if row.state in ("fresh", "stale") and reset:
        when = "resets in" if reset[0].isdigit() else "resets"
        shapes += [Text(0, 37, when, "dim", 10), Text(0, 50, reset, "dim", 10)]
    else:
        shapes.append(Text(0, 37, reset, "dim", 10))
    if dated:
        shapes.append(parts.stale_dot(_LIMIT_WIDTH - 3, 46.5))
    return Drawing(_LIMIT_WIDTH, _INNER, tuple(shapes))


# --- tokens -----------------------------------------------------------------------------------


def _today(usage: Usage) -> Drawing:
    new, write, read = (parts.short_tokens(n) for n in _amounts(usage))
    shapes = [
        *parts.head_line(_INNER, ("Today", "Day"), parts.short_cost(usage)),
        *parts.split_bar(usage.cost, 0, 16, _INNER, 5),
        *parts.head_line(_INNER, ("New",), new, 34),
        *_cache_line(47, "W", parts.WRITE, write),
        *_cache_line(60, "R", parts.READ, read),
    ]
    return Drawing(_INNER, 62, tuple(shapes))


def _cache_line(y: float, letter: str, color: str, amount: str) -> list[Shape]:
    return [Text(0, y, letter, color, weight=600), Text(_INNER, y, amount, align="right")]


def _today_flat(usage: Usage) -> Drawing:
    shapes = [
        *parts.head_line(_TODAY_WIDTH, ("Today",), parts.short_cost(usage)),
        *parts.split_bar(usage.cost, 0, 16, _TODAY_WIDTH, 5),
    ]
    names = (("New", "dim", 400), ("Write", parts.WRITE, 600), ("Read", parts.READ, 600))
    for i, ((name, color, weight), amount) in enumerate(zip(names, _amounts(usage), strict=True)):
        # The first column on the left, the last on the right, the other one between them.
        x, align = _TODAY_WIDTH * i / 2, ("left", "center", "right")[i]
        shapes.append(Text(x, 37, name, color, 10, weight, align))
        shapes.append(Text(x, 50, parts.short_tokens(amount), weight=400 if i else 600, align=align))
    return Drawing(_TODAY_WIDTH, _INNER, tuple(shapes))


def _amounts(usage: Usage) -> tuple[float, float, float]:
    return usage.tokens.new, usage.tokens.cache_write, usage.tokens.cache_read


def _days(view: WidgetView, measure: Measure, vertical: bool) -> Drawing:
    days = view.usage_days[-_DAYS:]
    usage = sum((d.usage for d in days), Usage())
    total = parts.short_cost(usage) if measure is Measure.COST else parts.short_tokens(usage.total_tokens)
    width, height, labels = (_INNER, 38, ("14 d", "14d")) if vertical else (_DAYS_WIDTH, 33, ("14 days",))
    chart, zones = parts.day_chart(days, measure, 0, 18, width, height)
    return Drawing(width, 18 + height + 1, (*parts.head_line(width, labels, total), *chart), zones)
