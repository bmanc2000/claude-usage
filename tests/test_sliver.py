"""The Sliver design and the parts it shares with others."""

from dataclasses import replace
from datetime import UTC, timedelta
from itertools import pairwise

import pytest

from claude_usage.models import Split, Usage
from claude_usage.ui.designs import DESIGNS, get_design, has_ranges, parts
from claude_usage.ui.designs.base import Box, Circle, Text
from claude_usage.ui.state import Design, Measure, StripState
from claude_usage.ui.theme import text_width
from claude_usage.view_model import empty_view
from tests.sample import NOW, TODAY, empty_limit, limit, usage, view

pytestmark = pytest.mark.usefixtures("qapp")  # measuring text needs it

STATE = StripState()
SLIVER = get_design(Design.SLIVER)
BIG = usage(999_900_000, 999_900_000, 999_900_000, (600.0, 600.0, 34.0))
SATURDAY = timedelta(hours=38)


def draw(gadget, v=None, vertical=True, state=STATE):
    return SLIVER.draw(gadget, vertical, v or view(), state)


def texts(drawing):
    return [s.text for s in drawing.shapes if isinstance(s, Text)]


def boxes(drawing, *colors):
    return [s for s in drawing.shapes if isinstance(s, Box) and s.color in colors]


# --- gadgets ----------------------------------------------------------------------------------


def test_gadgets():
    v = view([limit(), limit("seven_day"), limit("seven_day_opus")])
    assert SLIVER.gadgets(v, STATE) == ("five_hour", "seven_day", "seven_day_opus", "today", "days")
    assert draw("seven_day_sonnet", v) is None


def test_size():
    drawings = [(g, draw(g)) for g in SLIVER.gadgets(view(), STATE)]
    layout = SLIVER.arrange(drawings, True)
    assert (layout.width, layout.height) == (64, 8 + 37 + 13 + 37 + 13 + 62 + 13 + 57 + 8)
    assert {d.width for _, d in drawings} == {52}
    flat = [(g, draw(g, vertical=False)) for g in SLIVER.gadgets(view(), STATE)]
    assert SLIVER.arrange(flat, False).height == 64
    assert {d.height for _, d in flat} == {52}
    assert SLIVER.arrange([], True).height == 16


def test_limits(real_fonts):
    assert texts(draw("five_hour")) == ["5h", "23%", "2h 14m"]
    v = view([limit("seven_day_opus", 91.0, "bad", resets_in=SATURDAY)])
    drawing = draw("seven_day_opus", v)
    assert texts(drawing)[:2] == ["Opus", "91%"]
    assert texts(drawing)[2].endswith((" AM", " PM"))
    assert [b.color for b in boxes(drawing, "load", "warn", "hot")] == ["hot"]
    assert boxes(draw("seven_day"), "warn")[0].width == pytest.approx(0.64 * 52, abs=0.1)
    assert texts(draw("five_hour", vertical=False)) == ["5h", "23%", "resets in", "2h 14m"]
    assert texts(draw("seven_day", vertical=False))[2] == "resets"


@pytest.mark.parametrize("vertical", [True, False])
def test_old_numbers_have_a_dot_and_a_dim_percentage(vertical):
    def marks(v):
        drawing = draw("five_hour", v, vertical)
        percent = next(s for s in drawing.shapes if isinstance(s, Text) and s.text == "23%")
        return percent.color, [s.color for s in drawing.shapes if isinstance(s, Circle)]

    assert marks(view()) == ("ink", [])
    assert marks(view([limit(state="stale", age=47)])) == ("dim", ["warn"])
    assert marks(view(refresh_error="Couldn't refresh")) == ("ink", ["warn"])


@pytest.mark.parametrize("vertical", [True, False])
def test_limits_without_a_number(real_fonts, vertical):
    waiting = replace(limit(state="reset"), used_pct=None)
    for row, text in ((waiting, "waiting"), (empty_limit(), "no data")):
        drawing = draw("five_hour", view([row]), vertical)
        assert texts(drawing) == ["5h", text]
        assert [b.color for b in drawing.shapes if isinstance(b, Box)] == ["track"]


def test_today(real_fonts):
    drawing = draw("today")
    assert texts(drawing) == ["Today", "$47", "New", "1.0M", "W", "3.0M", "R", "49.0M"]
    bars = boxes(drawing, "load", "out", "in")
    assert [b.color for b in bars] == ["load", "out", "in"]
    assert bars[0].width > bars[1].width > bars[2].width  # by cost, though most tokens are cache reads
    assert texts(draw("today", vertical=False)) == ["Today", "$47", "New", "1.0M", "Write", "3.0M", "Read", "49.0M"]


def test_days_follow_the_measure(real_fonts):
    v = view(days=[usage()] * 20 + [Usage(untyped_tokens=5_000_000)])
    cost, tokens = draw("days", v), draw("days", v, state=replace(STATE, measure=Measure.TOKENS))
    assert texts(cost) == ["14 d", "$608"]
    assert texts(tokens) == ["14 d", "694M"]
    assert not boxes(cost, "dim")
    assert len(boxes(tokens, "dim")) == 1
    assert [z.key for z in cost.zones] == [(TODAY - timedelta(days=13 - i)).isoformat() for i in range(14)]
    assert SLIVER.chart_days(STATE) == 14
    assert not has_ranges(SLIVER, STATE)


@pytest.mark.parametrize("vertical", [True, False])
@pytest.mark.parametrize("measure", Measure)
@pytest.mark.parametrize(
    "today", [BIG, usage(dollars=(1234.0, 0, 0)), usage(dollars=(99_949.0, 0, 0)), usage(99_900_000)]
)
def test_every_text_stays_in_its_gadget_beside_the_others(real_fonts, vertical, measure, today):
    keys = ("five_hour", "seven_day", "seven_day_sonnet", "seven_day_oauth_apps")
    # Every hour of a week, so the widest day and time are there in any time zone.
    resets = [timedelta(hours=23, minutes=59), *(timedelta(hours=h, minutes=30) for h in range(24, 8 * 24))]
    rows = [(keys[1], r) for r in resets] + [(k, resets[0]) for k in keys]
    v = view(
        [limit(k, 100.0, "bad", s, r) for k, r in rows for s in ("fresh", "stale")],
        days=[today],
    )
    # A gadget is drawn from the first limit with its key, so look at each limit alone.
    pictures = [draw(r.key, replace(v, limits=[r]), vertical) for r in v.limits]
    pictures += [draw(g, v, vertical, replace(STATE, measure=measure)) for g in ("today", "days")]
    for drawing in (*pictures, *(draw(g, empty_view(NOW), vertical) for g in ("five_hour", "today", "days"))):
        lines = {}
        for s in drawing.shapes:
            if isinstance(s, Text):
                left = s.x - s.width * {"left": 0, "center": 0.5, "right": 1}[s.align]
                lines.setdefault(s.y, []).append((left, left + s.width, s.text))
            elif isinstance(s, Circle):
                lines.setdefault(round(s.y + 3.5), []).append((s.x - s.radius, s.x + s.radius, "dot"))
        for line in lines.values():
            line.sort()
            assert line[0][0] >= -0.01, line
            assert line[-1][1] <= drawing.width + 0.01, line
            assert all(a[1] + 2 <= b[0] for a, b in pairwise(line)), line
        assert max(lines) <= drawing.height


# --- parts ------------------------------------------------------------------------------------


def test_names_of_limits():
    keys = ("five_hour", "seven_day", "seven_day_opus", "extra")
    assert [parts.limit_name(limit(k)) for k in keys] == ["5h", "Week", "Opus", "Extra"]


@pytest.mark.parametrize(
    ("left", "expected"),
    [
        (timedelta(hours=2, minutes=14), ("2h 14m",)),
        (timedelta(minutes=59, seconds=59), ("59m",)),
        (timedelta(hours=38), ("Sat 2 AM", "Sat 2a", "Sat")),
        (timedelta(hours=48, minutes=30), ("Sat 12:30 PM", "Sat 12:30p", "Sat")),
        (None, ("",)),
    ],
)
def test_short_resets(left, expected):
    assert parts.short_resets(limit(resets_in=left), NOW, UTC) == expected


@pytest.mark.parametrize(
    ("n", "text"),
    [
        (0, "0"),
        (999, "999"),
        (99_900, "99.9K"),
        (190_240_000, "190M"),
        (123_456, "123K"),
        (999_900, "1.0M"),
        (999_900_000, "1.0B"),
    ],
)
def test_short_tokens(n, text):
    assert parts.short_tokens(n) == text


def test_short_cost():
    amounts = {47.3: "$47", 1234: "$1,234", 9999.4: "$9,999", 12_345: "$12.3K", 123_456: "$123K"}
    for dollars, text in amounts.items():
        assert parts.short_cost(usage(dollars=(dollars, 0, 0))) == text
    assert parts.short_cost(Usage()) == "$0"
    assert parts.short_cost(Usage(untyped_tokens=5)) == "—"


def test_texts_that_do_not_fit(real_fonts):
    assert parts.fitting(("a long text", "text"), 25) == "text"
    short = parts.fitting(("a long text", "another"), 25)
    assert short.endswith("…")
    assert text_width(short, 11) <= 25
    assert parts.shortened("text", 1) == ""


def test_split_bar():
    bar = parts.split_bar(Split(1, 1, 0, 0), 10, 0, 50, 5)
    assert [(b.x, b.width) for b in bar] == [(10, 50)]
    bar = parts.split_bar(Split(0, 1, 1_000_000, 2_000_000), 0, 0, 52, 5, untyped=1_000_000)
    assert [b.color for b in bar] == ["load", "out", "in", "dim"]
    assert bar[0].width == 1
    assert bar[-1].x + bar[-1].width == pytest.approx(52, abs=0.02)
    assert [b.color for b in parts.split_bar(Split(), 0, 0, 52, 5)] == ["track"]


@pytest.mark.parametrize(("count", "width"), [(14, 52), (30, 120), (90, 284), (7, 284)])
def test_day_chart(count, width):
    days = view(days=[usage(), Usage(), usage(dollars=(1, 0, 0))] * 30).usage_days[-count:]
    shapes, zones = parts.day_chart(days, Measure.COST, 5, 10, width, 40)
    bars = shapes[1:]
    assert min(b.x for b in bars) >= 5
    assert max(b.x + b.width for b in bars) == pytest.approx(5 + width, abs=0.05)
    assert min(b.y for b in bars) == pytest.approx(10, abs=0.01)
    assert all(b.y + b.height <= 50 for b in bars)
    assert (zones[0].x, zones[-1].x + zones[-1].width) == (5, pytest.approx(5 + width))
    for a, b in pairwise(zones):  # no gaps, in which the details would flicker
        assert a.x + a.width == pytest.approx(b.x)


def test_day_chart_without_anything():
    assert len(parts.day_chart([], Measure.COST, 0, 0, 52, 38)[0]) == 1
    shapes, zones = parts.day_chart(empty_view(NOW).usage_days[-14:], Measure.TOKENS, 0, 0, 52, 38)
    assert (len(shapes), len(zones)) == (1, 14)


def test_registered_designs():
    assert list(DESIGNS) == [Design.SLIVER, Design.PANELS, Design.DIALS, Design.WIDE]
