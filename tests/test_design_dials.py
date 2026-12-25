"""The Dials design."""

import math
from dataclasses import replace
from datetime import timedelta
from itertools import pairwise

import pytest

from claude_usage.models import Usage
from claude_usage.ui.designs import get_design, has_ranges
from claude_usage.ui.designs.base import Arc, Circle, Text
from claude_usage.ui.state import RANGES, Design, Measure, StripState
from claude_usage.view_model import empty_view
from tests.sample import NOW, TODAY, empty_limit, limit, usage, view

pytestmark = pytest.mark.usefixtures("qapp")  # measuring text needs it

STATE = StripState(design=Design.DIALS)
DIALS = get_design(Design.DIALS)


def draw(gadget, v=None, vertical=True, state=STATE):
    return DIALS.draw(gadget, vertical, v or view(), state)


def texts(drawing):
    return [s.lead + s.text for s in drawing.shapes if isinstance(s, Text)]


def arcs(drawing):
    return [s for s in drawing.shapes if isinstance(s, Arc)]


def test_gadgets():
    v = view([limit(), limit("seven_day"), limit("seven_day_opus")])
    assert DIALS.gadgets(v, STATE) == ("five_hour", "seven_day", "seven_day_opus", "today", "days")
    assert draw("seven_day_sonnet", v) is None


def test_round_panes_and_a_rounded_square():
    upright = [(g, draw(g)) for g in DIALS.gadgets(view(), STATE)]
    layout = DIALS.arrange(upright, True)
    assert (layout.width, layout.height) == (104, 3 * 104 + 94 + 3 * 6)
    assert [p.radius for p in layout.panes] == [52, 52, 52, 14]
    flat = [(g, draw(g, vertical=False)) for g in DIALS.gadgets(view(), STATE)]
    layout = DIALS.arrange(flat, False)
    assert (layout.width, layout.height) == (4 * 104 + 3 * 6, 104)
    assert {(p.width, p.height) for p in layout.panes} == {(104, 104)}


def test_limits(real_fonts):
    drawing = draw("five_hour")
    assert texts(drawing) == ["23%", "5-hour", "2h 14m"]
    track, share = arcs(drawing)
    assert (track.color, track.end - track.start) == ("track", 360)
    assert (share.color, share.start, share.end) == ("load", 0, pytest.approx(0.23 * 360, abs=0.1))
    v = view([limit("seven_day_opus", 100.0, "bad", resets_in=timedelta(hours=38))])
    assert texts(draw("seven_day_opus", v))[:2] == ["100%", "Opus"]
    assert (arcs(draw("seven_day_opus", v))[1].color, arcs(draw("seven_day_opus", v))[1].end) == ("hot", 360)
    assert len(arcs(draw("five_hour", view([limit(pct=0.0)])))) == 1


def test_old_numbers_have_a_dot_and_a_dim_percentage():
    def marks(v):
        shapes = draw("five_hour", v).shapes
        percent = next(s for s in shapes if isinstance(s, Text) and s.text == "23%")
        return percent.color, [s.color for s in shapes if isinstance(s, Circle)]

    assert marks(view()) == ("ink", [])
    assert marks(view([limit(state="stale", age=47)])) == ("dim", ["warn"])
    assert marks(view(refresh_error="Couldn't refresh")) == ("ink", ["warn"])


def test_limits_without_a_number(real_fonts):
    waiting = replace(limit(state="reset"), used_pct=None)
    for row, text in ((waiting, "waiting"), (empty_limit(), "no data")):
        drawing = draw("five_hour", view([row]))
        assert texts(drawing) == ["5-hour", text]
        assert [a.color for a in arcs(drawing)] == ["track"]


def test_today():
    drawing = draw("today")
    assert texts(drawing) == ["Today", "$47", "W 3.0M", "R 49.0M"]
    rings = arcs(drawing)
    assert [a.color for a in rings] == ["load", "out", "in"]
    lengths = [a.end - a.start for a in rings]
    assert lengths == sorted(lengths, reverse=True)  # by cost, though most tokens are cache reads
    assert sum(lengths) + 3 * 4 == pytest.approx(360, abs=0.3)
    cost = next(s for s in drawing.shapes if isinstance(s, Text) and s.text == "$47")
    assert cost.size == max(s.size for s in drawing.shapes if isinstance(s, Text))


def test_ring_of_today_when_a_part_is_small_or_missing():
    def ring(*dollars):
        return arcs(draw("today", view(days=[usage(dollars=dollars)])))

    assert min(a.end - a.start for a in ring(1000.0, 0.001, 0.001)) >= 2
    assert [(a.color, a.end - a.start) for a in ring(5.0, 0, 0)] == [("load", 360)]
    assert [a.color for a in ring(0, 0, 0)] == ["track"]
    assert "—" in texts(draw("today", view(days=[usage(dollars=(0, 0, 0))])))


def test_days_follow_the_range_and_the_measure(real_fonts):
    v = view(days=[usage()] * 60 + [Usage(untyped_tokens=5_000_000)])
    for days in RANGES:
        state = replace(STATE, range_days=days)
        drawing = draw("days", v, state=state)
        assert texts(drawing)[0] == f"{days} days"
        assert [z.key for z in drawing.zones] == [
            (TODAY - timedelta(days=days - 1 - i)).isoformat() for i in range(days)
        ]
        assert DIALS.chart_days(state) == days
    assert has_ranges(DIALS, STATE)
    assert texts(draw("days", v)) == ["30 days", "$1,357"]
    assert texts(draw("days", v, state=replace(STATE, measure=Measure.TOKENS))) == ["30 days", "1.5B"]


BIG = [
    usage(99_900_000, 99_900_000, 99_900_000, dollars)
    for dollars in ((9999.0, 0, 0), (99_900.0, 0, 0), (0.001, 0, 0), (0, 0, 0))
]


def test_every_text_stays_inside_the_ring(real_fonts):
    keys = ("five_hour", "seven_day", "seven_day_sonnet", "seven_day_oauth_apps", "seven_day_a_very_long_name_of_it")
    resets = (timedelta(hours=23, minutes=59), timedelta(days=6, minutes=30), timedelta(days=5, hours=11, minutes=30))
    rows = [limit(k, 100.0, "bad", "stale", r) for k in keys for r in resets]
    rows += [replace(limit(k, state="reset"), used_pct=None) for k in keys] + [empty_limit(k) for k in keys]
    pictures = [draw(r.key, view([r])) for r in rows] + [draw("today", view(days=[u])) for u in [*BIG, Usage()]]
    for drawing in pictures:
        written = [s for s in drawing.shapes if isinstance(s, Text)]
        for s in written:
            assert (s.x, s.align) == (48, "center")
            # Digits and capitals are about 0.7 of the size high, and nothing here reaches far below the baseline.
            farthest = max(abs(s.y - 48), abs(s.y - 0.7 * s.size - 48))
            assert math.hypot(s.width / 2, farthest) <= 39, s
        for a, b in pairwise(sorted(written, key=lambda s: s.y)):
            assert b.y - 0.7 * b.size >= a.y + 2, (a, b)
        for dot in (s for s in drawing.shapes if isinstance(s, Circle)):
            assert dot.y + dot.radius <= 48 + 39
            assert dot.y - dot.radius >= max(s.y for s in written) + 2


@pytest.mark.parametrize("vertical", [True, False])
@pytest.mark.parametrize("measure", Measure)
def test_texts_of_the_chart_fit(real_fonts, vertical, measure):
    for v in (*(view(days=[u] * 90) for u in BIG), empty_view(NOW)):
        for days in RANGES:
            drawing = draw("days", v, vertical, replace(STATE, measure=measure, range_days=days))
            label, total = (s for s in drawing.shapes if isinstance(s, Text))
            assert (label.x, total.x) == (4, 92)
            assert label.x + label.width + 2 <= total.x - total.width
            assert all(z.x >= 4 and z.x + z.width <= 92.01 and z.y + z.height <= drawing.height for z in drawing.zones)
