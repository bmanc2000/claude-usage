"""Wide: 300 px wide, the full view: limits, a table of tokens and costs, and the daily chart. After ``make.wide`` in
the mockup.
"""

from typing import TYPE_CHECKING

from claude_usage.details import format_day
from claude_usage.models import Usage
from claude_usage.ui.designs import parts
from claude_usage.ui.designs.base import PANE_GAP, Box, Drawing, Layout, Place, Shape, Text, Zone, bar
from claude_usage.ui.state import RANGES, Measure
from claude_usage.ui.theme import text_width
from claude_usage.view_model import format_tokens
from claude_usage.win32.glass import Shape as Pane

if TYPE_CHECKING:
    from collections.abc import Iterable, Sequence

    from claude_usage.models import DayUsage
    from claude_usage.ui.state import StripState
    from claude_usage.view_model import LimitRow, WidgetView

_RADIUS = 8
_PADDING = 8
_INNER = 284
_FLAT_HEIGHT = 134  # of every pane's content when flat

_HEADING = 18  # above the first limit
_LIMIT_GAP = 12
_FLAT_LIMIT_GAP = 24  # at most
_IN_COLUMN = 3  # limits above each other when flat

_COLUMNS = (("today", "Today", 160), ("week", "7 days", 222), ("month", "30 days", _INNER))  # key, name, right side
_BLEED = 4  # that the marks behind texts reach beyond them
_TODAY_LEFT = 114

_SWITCH_TOP, _SWITCH_HEIGHT = 18, 18
_CHART_TOP = 44


class Wide:
    thickness = 300

    def gadgets(self, view: WidgetView, state: StripState) -> Sequence[str]:
        return (*(row.key for row in view.limits), "month", "days")

    def draw(self, gadget: str, vertical: bool, view: WidgetView, state: StripState) -> Drawing | None:
        if gadget == "month":
            return _table(view, vertical)
        if gadget == "days":
            return _days(view.usage_days[-state.range_days :], state, vertical)
        row = next((r for r in view.limits if r.key == gadget), None)
        return None if row is None else _limit(row, view)

    def arrange(self, drawings: Sequence[tuple[str, Drawing]], vertical: bool) -> Layout:
        """The limits share a pane; the table and the chart have one each."""
        limits = [(g, d) for g, d in drawings if g not in ("month", "days")]
        places: list[Place] = []
        panes: list[Pane] = []
        at = 0.0
        if limits:
            width, height = self.thickness, _FLAT_HEIGHT + 2 * _PADDING
            if vertical:
                places += _column(limits, _PADDING, _PADDING, _LIMIT_GAP)
                height = places[-1].y + places[-1].height + _PADDING
            else:
                columns = [limits[i : i + _IN_COLUMN] for i in range(0, len(limits), _IN_COLUMN)]
                content = sum(d.height for _, d in columns[0])
                gap = min(_FLAT_LIMIT_GAP, (_FLAT_HEIGHT - content) / max(len(columns[0]) - 1, 1))
                for i, column in enumerate(columns):
                    top = _PADDING + (_HEADING if i else 0)
                    places += _column(column, _PADDING + i * (_INNER + 2 * _PADDING), top, gap)
                width = len(columns) * (_INNER + 2 * _PADDING)
            panes.append(Pane(0, 0, width, height, _RADIUS))
            at = (height if vertical else width) + PANE_GAP
        for gadget, d in drawings[len(limits) :]:
            width, height = d.width + 2 * _PADDING, d.height + 2 * _PADDING
            x, y = (0, at) if vertical else (at, 0)
            places.append(Place(gadget, x, y, width, height, _PADDING))
            panes.append(Pane(x, y, width, height, _RADIUS))
            at += (height if vertical else width) + PANE_GAP
        length = max(at - PANE_GAP, 1)
        across = self.thickness if vertical else _FLAT_HEIGHT + 2 * _PADDING
        return Layout(*((across, length) if vertical else (length, across)), tuple(places), tuple(panes))

    def chart_days(self, state: StripState) -> int:
        return state.range_days


def _column(limits: Sequence[tuple[str, Drawing]], x: float, y: float, gap: float) -> list[Place]:
    places = []
    for gadget, d in limits:
        places.append(Place(gadget, x, y, d.width, d.height))
        y += d.height + gap
    return places


# --- limits -----------------------------------------------------------------------------------


def _limit(row: LimitRow, view: WidgetView) -> Drawing:
    """The first one has the heading of them all above it."""
    shapes: list[Shape] = []
    top = 0
    if row is view.limits[0]:
        plan = parts.shortened(view.plan or "", _INNER / 2, weight=600)
        shapes += parts.head_line(_INNER, ("Plan limits",), plan, value_color="dim")
        top = _HEADING
    percent = parts.limit_percent(row)
    room = _INNER - (text_width(percent, 11, 600) + 6 if percent else 0)
    shapes.append(Text(0, top + 10, parts.shortened(row.label, room)))
    if percent:
        color = "dim" if row.state == "stale" else "ink"
        shapes.append(Text(_INNER, top + 10, percent, color, weight=600, align="right"))
    share = None if row.used_pct is None else row.used_pct / 100
    shapes += bar(0, top + 16, _INNER, 5, share, parts.LIMIT_COLORS[row.color])
    shapes.append(Text(0, top + 34, parts.shortened(row.reset_text, _INNER - 12, 10), "dim", 10))
    if parts.is_dated(row, view):
        shapes.append(parts.stale_dot(_INNER - 4, top + 30.5))
    return Drawing(_INNER, top + 36, tuple(shapes))


# --- table ------------------------------------------------------------------------------------


def _table(view: WidgetView, vertical: bool) -> Drawing:
    """Tokens by type and the estimated cost, in a column for each period, and how the last 30 days divide."""
    periods = (view.today, view.week, view.month)
    rows = [
        ("New (input + output)", parts.NEW, [u.tokens.new for u in periods]),
        ("Cache write", parts.WRITE, [u.tokens.cache_write for u in periods]),
        ("Cache read", parts.READ, [u.tokens.cache_read for u in periods]),
    ]
    if view.month.untyped_tokens:  # or the rows would not add up to the total
        rows.append(("Type unknown", parts.UNTYPED, [u.untyped_tokens for u in periods]))
    pitch = 17 if vertical else 15 if len(rows) == 3 else 13

    shapes: list[Shape] = [Text(0, 10, "Tokens", "dim")]
    shapes += [Text(right, 10, name, "dim", align="right") for _, name, right in _COLUMNS]
    y = 12 + pitch
    for name, color, amounts in rows:
        shapes += [Box(0, y - 8, 3, 9, color, 1, 1), Text(8, y, name), *_cells(y, map(_tokens, amounts))]
        y += pitch
    y += 2
    shapes += [Box(0, y - 12, _INNER, 1, "track"), Text(0, y, "Total", weight=600)]
    shapes += _cells(y, (_tokens(u.total_tokens) for u in periods), weight=600)

    cost_top, cost_height = (y + 8, 22) if vertical else (y + 5, 20)
    cost_y = cost_top + cost_height / 2 + 4.5
    shapes.append(Box(-_BLEED, cost_top, _INNER + 2 * _BLEED, cost_height, "track", 1, 4))
    shapes.append(Text(0, cost_y, "Estimated cost", weight=600))
    shapes += _cells(cost_y, map(parts.short_cost, periods), 13, 600)

    height = cost_top + cost_height + 34 if vertical else _FLAT_HEIGHT
    month = view.month
    first, second = height - (18 if vertical else 17), height - (3 if vertical else 4)
    shapes += [
        Text(0, first, "Share of tokens", "dim", 10),
        *parts.split_bar(month.tokens, 84, first - 6, _INNER - 84, 5, month.untyped_tokens),
        Text(0, second, "Share of cost", "dim", 10),
        *parts.split_bar(month.cost, 84, second - 6, _INNER - 84, 5),
    ]

    zones = []
    left = _TODAY_LEFT
    for key, _, right in _COLUMNS:
        zones.append(Zone(left, -_BLEED, right + _BLEED - left, cost_top + cost_height + _BLEED, key))
        left = right + _BLEED
    return Drawing(_INNER, height, tuple(shapes), tuple(zones))


def _tokens(n: float) -> str:
    return format_tokens(int(n))


def _cells(y: float, texts: Iterable[str], size: int = 11, weight: int = 400) -> list[Shape]:
    pairs = zip(_COLUMNS, texts, strict=True)
    return [Text(right, y, text, size=size, weight=weight, align="right") for (_, _, right), text in pairs]


# --- chart ------------------------------------------------------------------------------------


def _days(days: Sequence[DayUsage], state: StripState, vertical: bool) -> Drawing:
    usage = sum((d.usage for d in days), Usage())
    by_cost = state.measure is Measure.COST
    name, total = ("Estimated cost", parts.short_cost(usage)) if by_cost else ("Tokens", _tokens(usage.total_tokens))
    height = 146 if vertical else _FLAT_HEIGHT
    axis = height - 18
    chart, zones = parts.day_chart(days, state.measure, 0, _CHART_TOP, _INNER, axis - _CHART_TOP)
    switches, switch_zones = _switches(state)
    shapes = [
        Text(0, 10, f"Last {state.range_days} days", "dim"),
        Text(_INNER - text_width(total, 13, 600) - 6, 10, name, "dim", align="right"),
        Text(_INNER, 10, total, size=13, weight=600, align="right"),
        *switches,
        *chart,
    ]
    if days:
        shapes.append(Text(0, height - 4, format_day(days[0].day), "dim", 10))
        shapes.append(Text(_INNER, height - 4, "Today", "dim", 10, align="right"))
    return Drawing(_INNER, height, tuple(shapes), (*switch_zones, *zones))


def _switches(state: StripState) -> tuple[list[Shape], list[Zone]]:
    """What the chart shows, on the left, and for how many days, on the right. The controller handles their keys."""
    unit = "days"
    end = _INNER - text_width(unit, 11) - 5
    options = [(0, 34, "Cost", "measure:cost", state.measure is Measure.COST)]
    options.append((38, 50, "Tokens", "measure:tokens", state.measure is Measure.TOKENS))
    for i, days in enumerate(RANGES):
        left = end - 28 - 32 * (len(RANGES) - 1 - i)
        options.append((left, 28, str(days), f"range:{days}", state.range_days == days))
    baseline = _SWITCH_TOP + 13
    shapes: list[Shape] = [Text(_INNER, baseline, unit, "dim", align="right")]
    zones = []
    for x, width, text, key, chosen in options:
        if chosen:
            shapes.append(Box(x, _SWITCH_TOP, width, _SWITCH_HEIGHT, "track", 1, 4))
        shapes.append(Text(x + width / 2, baseline, text, "ink" if chosen else "dim", align="center"))
        zones.append(Zone(x, _SWITCH_TOP, width, _SWITCH_HEIGHT, key))
    return shapes, zones
