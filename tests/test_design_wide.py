"""The Wide design."""

from dataclasses import replace
from datetime import timedelta
from itertools import pairwise

import pytest

from claude_usage.models import Usage
from claude_usage.ui.designs import get_design, has_ranges
from claude_usage.ui.designs.base import Box, Circle, Text
from claude_usage.ui.state import Design, Measure, StripState
from claude_usage.view_model import empty_view
from tests.sample import NOW, TODAY, empty_limit, limit, usage, view

pytestmark = pytest.mark.usefixtures("qapp")  # measuring text needs it

STATE = StripState(design=Design.WIDE)
WIDE = get_design(Design.WIDE)
BIG = usage(999_900_000, 999_900_000, 999_900_000, (60_000.0, 39_000.0, 900.0), untyped_tokens=999_900_000)
SATURDAY = timedelta(hours=38)


def draw(gadget, v=None, vertical=True, state=STATE):
    return WIDE.draw(gadget, vertical, v or view(), state)


def arrange(v, vertical=True):
    drawings = [(g, draw(g, v, vertical)) for g in WIDE.gadgets(v, STATE)]
    return WIDE.arrange(drawings, vertical), drawings


def texts(drawing):
    return [s.text for s in drawing.shapes if isinstance(s, Text)]


def bars(drawing):
    return [s for s in drawing.shapes if isinstance(s, Box) and s.color in ("load", "warn", "hot", "out", "in", "dim")]


def stale(row, old="47 min old"):
    return replace(row, state="stale", reset_text=f"{row.reset_text} · {old}")


# --- layout -----------------------------------------------------------------------------------


def test_gadgets():
    v = view([limit(), limit("seven_day"), limit("seven_day_opus")])
    assert WIDE.gadgets(v, STATE) == ("five_hour", "seven_day", "seven_day_opus", "month", "days")
    assert draw("seven_day_sonnet", v) is None


def test_upright_layout():
    layout, _ = arrange(view())
    assert layout.width == WIDE.thickness == 300
    assert {(p.x, p.width) for p in layout.panes} == {(0, 300)}
    assert [b.y - a.y - a.height for a, b in pairwise(layout.panes)] == [6, 6]
    assert layout.panes[-1].y + layout.panes[-1].height == layout.height


@pytest.mark.parametrize("count", [1, 2, 3, 4, 7])
@pytest.mark.parametrize("vertical", [True, False])
def test_limits_share_a_pane(vertical, count):
    v = view([limit(f"seven_day_{i}") for i in range(count)])
    layout, drawings = arrange(v, vertical)
    assert len(layout.panes) == 3
    if not vertical:
        assert layout.height == 150
        assert {p.height for p in layout.panes} == {150}
        assert layout.width == 300 * (1 + (count - 1) // 3) + 6 + 300 + 6 + 300
    first = layout.panes[0]
    places = layout.places[:count]
    for p in places:
        assert first.x + 8 <= p.x
        assert p.x + p.width <= first.x + first.width - 8
        assert first.y + 8 <= p.y
        assert p.y + p.height <= first.y + first.height - 8
    for a, b in pairwise(places):
        assert a.y + a.height < b.y or a.x + a.width < b.x
    # The strip leaves out what there is no room for, from the end.
    for n in range(len(drawings)):
        assert len(WIDE.arrange(drawings[:n], vertical).places) == n


# --- limits -----------------------------------------------------------------------------------


def test_limits(real_fonts):
    v = view([limit(), limit("seven_day_opus", 91.0, "bad", resets_in=SATURDAY)])
    reset = v.limits[0].reset_text
    assert texts(draw("five_hour", v)) == ["Plan limits", "Max plan", "Current session (5-hour)", "23%", reset]
    opus = draw("seven_day_opus", v)
    assert texts(opus) == ["Weekly · Opus", "91%", "Resets Sat 2:00 AM"]
    assert [b.color for b in bars(opus)] == ["hot"]
    assert texts(draw("five_hour", view(plan=None)))[:2] == ["Plan limits", "Current session (5-hour)"]


def test_old_numbers_have_their_age_a_dot_and_a_dim_percentage(real_fonts):
    def marks(v):
        drawing = draw("five_hour", v)
        percent = next(s for s in drawing.shapes if isinstance(s, Text) and s.text == "23%")
        return percent.color, [s.color for s in drawing.shapes if isinstance(s, Circle)]

    old = view([stale(limit())])
    assert marks(view()) == ("ink", [])
    assert marks(old) == ("dim", ["warn"])
    assert texts(draw("five_hour", old))[-1].endswith("47 min old")
    assert marks(view(refresh_error="Couldn't refresh")) == ("ink", ["warn"])


def test_limits_without_a_number(real_fonts):
    waiting = replace(limit(state="reset"), used_pct=None, reset_text="reset — waiting for new data")
    for row in (waiting, empty_limit()):
        drawing = draw("five_hour", view([row], plan=None))
        assert texts(drawing) == ["Plan limits", "Current session (5-hour)", row.reset_text]
        assert bars(drawing) == []


# --- table ------------------------------------------------------------------------------------


@pytest.mark.parametrize("vertical", [True, False])
def test_table(vertical):
    drawing = draw("month", view(days=[usage()] * 30), vertical)
    # fmt: off
    assert texts(drawing) == [
        "Tokens", "Today", "7 days", "30 days",
        "New (input + output)", "1.0M", "7.0M", "30.0M",
        "Cache write", "3.0M", "21.0M", "90.0M",
        "Cache read", "49.0M", "343.0M", "1.5B",
        "Total", "53.0M", "371.0M", "1.6B",
        "Estimated cost", "$47", "$328", "$1,404",
        "Share of tokens", "Share of cost",
    ]
    # fmt: on
    dollars = next(s for s in drawing.shapes if isinstance(s, Text) and s.text == "$47")
    assert (dollars.size, dollars.weight) == (13, 600)
    split = [b for b in bars(drawing) if b.x >= 84]
    assert [b.color for b in split] == ["load", "out", "in"] * 2
    assert split[2].width > split[1].width > split[0].width  # by tokens
    assert split[3].width > split[4].width > split[5].width  # by cost


@pytest.mark.parametrize("vertical", [True, False])
def test_columns_of_the_table_are_zones(vertical):
    drawing = draw("month", vertical=vertical)
    assert [z.key for z in drawing.zones] == ["today", "week", "month"]
    for name, key in (("Today", "today"), ("7 days", "week"), ("30 days", "month")):
        s = next(s for s in drawing.shapes if isinstance(s, Text) and s.text == name)
        assert [z.key for z in drawing.zones if z.contains(s.x - 1, s.y)] == [key]
    for a, b in pairwise(drawing.zones):
        assert a.x + a.width == b.x


def test_tokens_of_unknown_type_get_a_row(real_fonts):
    drawing = draw("month", view(days=[Usage(untyped_tokens=5_000_000), usage()]))
    shown = texts(drawing)
    at = shown.index("Type unknown")
    assert shown[at : at + 4] == ["Type unknown", "0", "5.0M", "5.0M"]
    assert "Type unknown" not in texts(draw("month"))


def test_unknown_cost():
    v = view(days=[Usage(untyped_tokens=5_000_000)])
    shown = texts(draw("month", v))
    at = shown.index("Estimated cost")
    assert shown[at + 1 : at + 4] == ["—"] * 3
    assert "—" in texts(draw("days", v))


# --- chart ------------------------------------------------------------------------------------


@pytest.mark.parametrize("days", [7, 30, 90])
def test_chart_follows_the_range(days):
    state = replace(STATE, range_days=days)
    drawing = draw("days", state=state)
    assert WIDE.chart_days(state) == days
    first = TODAY - timedelta(days=days - 1)
    keys = [z.key for z in drawing.zones if ":" not in z.key]
    assert keys == [(first + timedelta(days=i)).isoformat() for i in range(days)]
    shown = texts(drawing)
    assert shown[:3] == [f"Last {days} days", "Estimated cost", "$47"]
    assert shown[-2].endswith(f" {first.day}")
    assert shown[-1] == "Today"
    assert has_ranges(WIDE, STATE)


def test_chart_follows_the_measure():
    drawing = draw("days", view(days=[usage()] * 90), state=replace(STATE, measure=Measure.TOKENS))
    assert texts(drawing)[:3] == ["Last 30 days", "Tokens", "1.6B"]


def test_switches():
    drawing = draw("days", state=replace(STATE, measure=Measure.TOKENS, range_days=90))
    switches = [z for z in drawing.zones if ":" in z.key]
    assert [z.key for z in switches] == ["measure:cost", "measure:tokens", "range:7", "range:30", "range:90"]
    chosen = [b for b in drawing.shapes if isinstance(b, Box) and b.height == 18]
    assert [z.key for z in switches for b in chosen if z.x == b.x] == ["measure:tokens", "range:90"]
    for z in switches:
        assert sum(other.contains(z.x + 1, z.y + 1) for other in drawing.zones) == 1


# --- texts ------------------------------------------------------------------------------------


@pytest.mark.parametrize("vertical", [True, False])
@pytest.mark.parametrize("measure", Measure)
@pytest.mark.parametrize("today", [BIG, usage(dollars=(1234.0, 0, 0)), usage(dollars=(99_949.0, 0, 0))])
def test_every_text_stays_in_its_gadget_beside_the_others(real_fonts, vertical, measure, today):
    row = limit("seven_day_oauth_apps_with_a_name_that_is_much_too_long", 100.0, "bad")
    rows = [
        row,
        stale(limit(pct=100.0, resets_in=timedelta(hours=23, minutes=59)), "9999h old"),
        stale(limit("seven_day", 100.0, resets_in=timedelta(days=6, hours=11, minutes=30))),
        replace(limit(state="reset"), used_pct=None, reset_text="reset — waiting for new data"),
    ]
    plan = "A plan with a name that is much too long for it"
    drawings = [draw(r.key, view([r], plan=plan, refresh_error="x"), vertical) for r in rows]
    for v in (view(days=[today] * 90), view(days=[today]), empty_view(NOW)):
        drawings.append(draw("month", v, vertical))
        drawings += [
            draw("days", v, vertical, replace(STATE, measure=measure, range_days=days)) for days in (7, 30, 90)
        ]
    drawings.append(draw("five_hour", empty_view(NOW), vertical))
    for drawing in drawings:
        lines = {}
        for s in drawing.shapes:
            if isinstance(s, Text):
                left = s.x - s.width * {"left": 0, "center": 0.5, "right": 1}[s.align]
                lines.setdefault(round(s.y), []).append((left, left + s.width, s.text))
            elif isinstance(s, Circle):
                lines.setdefault(round(s.y + 3.5), []).append((s.x - s.radius, s.x + s.radius, "dot"))
        for line in lines.values():
            line.sort()
            assert line[0][0] >= -0.01, line
            assert line[-1][1] <= drawing.width + 0.01, line
            assert all(a[1] + 2 <= b[0] for a, b in pairwise(line)), line
        assert max(lines) <= drawing.height
        assert all(b - a >= 11 for a, b in pairwise(sorted(lines)))
