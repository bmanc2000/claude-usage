"""The Panels design."""

from dataclasses import replace
from datetime import timedelta
from itertools import pairwise

import pytest

from claude_usage.models import Split, Usage
from claude_usage.ui.designs import get_design, has_ranges, parts
from claude_usage.ui.designs.base import Box, Circle, Text
from claude_usage.ui.state import RANGES, Design, Measure, StripState
from claude_usage.view_model import empty_view
from tests.sample import NOW, TODAY, empty_limit, limit, usage, view

pytestmark = pytest.mark.usefixtures("qapp")  # measuring text needs it

STATE = StripState(design=Design.PANELS)
PANELS = get_design(Design.PANELS)
BIG = usage(999_900_000, 999_900_000, 999_900_000, (600.0, 600.0, 34.0))


def draw(gadget, v=None, vertical=True, state=STATE):
    return PANELS.draw(gadget, vertical, v or view(), state)


def texts(drawing):
    return [s.text for s in drawing.shapes if isinstance(s, Text)]


def test_gadgets():
    v = view([limit(), limit("seven_day"), limit("seven_day_opus")])
    assert PANELS.gadgets(v, STATE) == ("five_hour", "seven_day", "seven_day_opus", "today", "days")
    assert draw("seven_day_sonnet", v) is None


def test_every_gadget_has_a_pane():
    upright = [(g, draw(g)) for g in PANELS.gadgets(view(), STATE)]
    layout = PANELS.arrange(upright, True)
    assert (layout.width, layout.height) == (136, 38 + 38 + 76 + 86 + 4 * 16 + 3 * 6)
    assert [p.radius for p in layout.panes] == [8] * 4
    flat = [(g, draw(g, vertical=False)) for g in PANELS.gadgets(view(), STATE)]
    layout = PANELS.arrange(flat, False)
    assert (layout.width, layout.height) == (4 * 136 + 3 * 6, 86 + 16)
    assert {(d.width, d.height) for _, d in flat} == {(120, 86)}


@pytest.mark.parametrize("vertical", [True, False])
def test_limits(real_fonts, vertical):
    assert texts(draw("five_hour", vertical=vertical)) == ["5-hour", "23%", "Resets in 2h 14m"]
    v = view([limit("seven_day_opus", 91.0, "bad", resets_in=timedelta(hours=38))])
    drawing = draw("seven_day_opus", v, vertical)
    name, percent, reset = texts(drawing)
    assert (name, percent) == ("Weekly · Opus", "91%")
    assert reset.startswith("Resets ")
    assert reset.endswith((" AM", " PM"))
    track, filled = (s for s in drawing.shapes if isinstance(s, Box))
    assert (track.color, filled.color) == ("track", "hot")
    assert filled.width == pytest.approx(0.91 * 120, abs=0.1)
    assert len(texts(draw("five_hour", view([limit(resets_in=None)]), vertical))) == 2


@pytest.mark.parametrize("vertical", [True, False])
def test_old_numbers(real_fonts, vertical):
    def marks(v):
        drawing = draw("five_hour", v, vertical)
        percent = next(s for s in drawing.shapes if isinstance(s, Text) and s.text == "23%")
        return percent.color, texts(drawing)[-1], [s.color for s in drawing.shapes if isinstance(s, Circle)]

    assert marks(view()) == ("ink", "Resets in 2h 14m", [])
    assert marks(view([limit(state="stale", age=47)])) == ("dim", "47 min old", ["warn"])
    assert marks(view(refresh_error="Couldn't refresh")) == ("ink", "Resets in 2h 14m", ["warn"])


@pytest.mark.parametrize("vertical", [True, False])
def test_limits_without_a_number(real_fonts, vertical):
    waiting = replace(limit(state="reset"), used_pct=None)
    for row, text in ((waiting, "Waiting for new data"), (empty_limit(), "No data yet")):
        drawing = draw("five_hour", view([row]), vertical)
        assert [t for t in texts(drawing) if t != "—"] == ["5-hour", text]
        assert [b.color for b in drawing.shapes if isinstance(b, Box)] == ["track"]


@pytest.mark.parametrize("vertical", [True, False])
def test_today(real_fonts, vertical):
    drawing = draw("today", vertical=vertical)
    rows = ["New", "1.0M", "$20", "Write", "3.0M", "$17", "Read", "49.0M", "$9.80"]
    assert texts(drawing) == ["Today", "$47", *rows]
    assert [b.color for b in drawing.shapes if isinstance(b, Box)] == ["load", "out", "in"] * 2


def test_today_without_a_known_cost():
    unknown = usage(dollars=(0, 0, 0))
    assert [t for t in texts(draw("today", view(days=[unknown]))) if t in ("—", "$0")] == ["—"] * 4
    partly = usage(read=0, dollars=(20.0, 0, 0))
    assert texts(draw("today", view(days=[partly])))[4::3] == ["$20", "—", "$0"]


def test_days_follow_the_range_and_the_measure(real_fonts):
    v = view(days=[usage()] * 60 + [Usage(untyped_tokens=5_000_000)])
    for days in RANGES:
        state = replace(STATE, range_days=days)
        drawing = draw("days", v, state=state)
        assert texts(drawing)[0] == f"{days} days"
        assert [z.key for z in drawing.zones] == [
            (TODAY - timedelta(days=days - 1 - i)).isoformat() for i in range(days)
        ]
        assert PANELS.chart_days(state) == days
    assert has_ranges(PANELS, STATE)
    assert texts(draw("days", v)) == ["30 days", "$1,357"]
    assert texts(draw("days", v, state=replace(STATE, measure=Measure.TOKENS))) == ["30 days", "1.5B"]


@pytest.mark.parametrize(("count", "width"), [(7, 120), (30, 120), (90, 120), (30, 88), (90, 88)])
def test_narrow_charts_stay_in_their_width(count, width):
    days = view(days=[usage()] * 90).usage_days[-count:]
    shapes, zones = parts.narrow_day_chart(days, Measure.COST, 4, 10, width, 40)
    bars = shapes[1:]
    assert min(b.x for b in bars) == 4
    assert max(b.x + b.width for b in bars) == pytest.approx(4 + width, abs=0.05)
    assert (zones[0].x, zones[-1].x + zones[-1].width) == (4, pytest.approx(4 + width))
    for a, b in pairwise(zones):
        assert a.x + a.width == pytest.approx(b.x)
    # The middle of every bar is in the zone of its day.
    for i, zone in enumerate(zones):
        assert zone.contains(bars[3 * i].x + bars[3 * i].width / 2, 20)
    assert len(parts.narrow_day_chart([], Measure.COST, 0, 0, width, 40)[0]) == 1


@pytest.mark.parametrize("vertical", [True, False])
@pytest.mark.parametrize("measure", Measure)
@pytest.mark.parametrize(
    "today",
    [
        BIG,
        usage(99_900_000, 99_900_000, 99_900_000, (9999.0, 9999.0, 9999.0)),
        usage(99_900_000, 99_900_000, 99_900_000, (99_900.0, 99_900.0, 99_900.0)),
        usage(99_900_000, 99_900_000, 99_900_000, (0.001, 0.001, 0.001)),
        Usage(Split(1, 1, 1, 1)),
    ],
)
def test_every_text_stays_in_its_gadget_beside_the_others(real_fonts, vertical, measure, today):
    keys = ("five_hour", "seven_day", "seven_day_sonnet", "seven_day_oauth_apps", "seven_day_a_very_long_name_of_it")
    resets = (timedelta(hours=23, minutes=59), timedelta(days=6, minutes=30), timedelta(days=5, hours=11, minutes=30))
    rows = [limit(k, 100.0, "bad", s, r) for k in keys for r in resets for s in ("fresh", "stale")]
    rows += [replace(limit(k, state="reset"), used_pct=None) for k in keys] + [empty_limit(k) for k in keys]
    v = view(days=[today] * 90)
    pictures = [
        draw(r.key, replace(v, limits=[r], refresh_error=error), vertical) for r in rows for error in (None, "error")
    ]
    states = [replace(STATE, measure=measure, range_days=days) for days in RANGES]
    pictures += [draw(g, some, vertical, s) for g in ("today", "days") for some in (v, empty_view(NOW)) for s in states]
    for drawing in pictures:
        lines = {}
        for s in drawing.shapes:
            if isinstance(s, Text):
                left = s.x - s.width * {"left": 0, "center": 0.5, "right": 1}[s.align]
                lines.setdefault(s.y, []).append((left, left + s.width, s.text))
            elif isinstance(s, Circle):
                lines.setdefault(s.y + 3.5, []).append((s.x - s.radius, s.x + s.radius, "dot"))
        for line in lines.values():
            line.sort()
            assert line[0][0] >= -0.01, line
            assert line[-1][1] <= drawing.width + 0.01, line
            assert all(a[1] + 2 <= b[0] for a, b in pairwise(line)), line
        assert max(lines) <= drawing.height
