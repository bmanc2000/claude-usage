"""Docking, snapping and where the toolbar and the flyout go."""

import pytest

from claude_usage import placement
from claude_usage.placement import Display, Edge, Rect

# A main display with a taskbar at the bottom, one at 150% to its left and higher up, and one above it.
MAIN = Display("main", Rect(0, 0, 1920, 1080), Rect(0, 0, 1920, 1032), primary=True)
LEFT = Display("left", Rect(-1707, -300, 1707, 960), Rect(-1707, -300, 1707, 912))
ABOVE = Display("above", Rect(200, -1440, 2560, 1440), Rect(200, -1440, 2560, 1440))
ALL = (MAIN, LEFT, ABOVE)
EDGES = (Edge.LEFT, Edge.RIGHT, Edge.TOP, Edge.BOTTOM)


# --- docking ----------------------------------------------------------------------------------


@pytest.mark.parametrize("display", ALL)
@pytest.mark.parametrize("edge", EDGES)
@pytest.mark.parametrize("along", [0, 0.25, 0.5, 1])
def test_docked_strip_touches_its_edge_at_its_place_along_it(display, edge, along):
    size = (64, 542) if placement.is_vertical(edge) else (730, 64)
    r, work = placement.dock(display.work, edge, *size, along), display.work
    assert (r.width, r.height) == size
    touching = {Edge.LEFT: r.x == work.x, Edge.RIGHT: r.right == work.right}
    touching |= {Edge.TOP: r.y == work.y, Edge.BOTTOM: r.bottom == work.bottom}
    assert touching[edge]
    if placement.is_vertical(edge):
        assert r.y - work.y == round(along * (work.height - 542))
    else:
        assert r.x - work.x == round(along * (work.width - 730))


@pytest.mark.parametrize("edge", EDGES)
def test_every_place_along_an_edge_is_found_again(edge):
    vertical = placement.is_vertical(edge)
    size = (64, 542) if vertical else (730, 64)
    room = LEFT.work.height - 542 if vertical else LEFT.work.width - 730
    for offset in range(room + 1):
        at = (LEFT.work.x, LEFT.work.y + offset) if vertical else (LEFT.work.x + offset, LEFT.work.y)
        along = placement.along_of(LEFT.work, edge, Rect(*at, *size))
        r = placement.dock(LEFT.work, edge, *size, along)
        assert (r.y - LEFT.work.y if vertical else r.x - LEFT.work.x) == offset


def test_place_along_an_edge_ends_at_the_corners():
    for y, along in ((-900, 0), (5000, 1)):
        assert placement.along_of(MAIN.work, Edge.RIGHT, Rect(0, y, 64, 542)) == along
    assert placement.along_of(MAIN.work, Edge.RIGHT, Rect(0, 50, 64, 2000)) == 0
    assert placement.dock(MAIN.work, Edge.RIGHT, 64, 542, 7).bottom == 1032
    assert placement.dock(MAIN.work, Edge.RIGHT, 64, 2000, 0.5).y == 0


# --- snapping ---------------------------------------------------------------------------------


def around(x, y, width=64, height=300):
    """A strip held in the middle."""
    return Rect(round(x - width / 2), round(y - height / 2), width, height)


@pytest.mark.parametrize(
    ("point", "expected"),
    [
        ((1900, 500), (MAIN, Edge.RIGHT)),
        ((1919, 500), (MAIN, Edge.RIGHT)),
        ((10, 500), (MAIN, Edge.LEFT)),
        ((-10, 200), (LEFT, Edge.RIGHT)),
        ((-1700, 0), (LEFT, Edge.LEFT)),
        ((-800, -290), (LEFT, Edge.TOP)),
        ((900, 1070), (MAIN, Edge.BOTTOM)),  # over the taskbar
        ((900, 1032 - 43), (MAIN, Edge.BOTTOM)),
        ((900, 1032 - 44), (MAIN, None)),  # though the strip's end is past the edge
        ((900, 43), (MAIN, Edge.TOP)),
        ((900, 44), (MAIN, None)),
        ((1920 - 44, 500), (MAIN, Edge.RIGHT)),  # the strip's side is 12 away
        ((1920 - 45, 500), (MAIN, None)),
        ((900, -20), (ABOVE, Edge.BOTTOM)),
        ((30, 10), (MAIN, Edge.TOP)),  # in a corner the nearer edge wins
        ((-5000, 100), (LEFT, Edge.LEFT)),  # off every display
    ],
)
def test_snapping(point, expected):
    assert placement.snap(ALL, *point, around(*point)) == expected


def test_pointer_near_an_edge_is_enough():
    far = Rect(500, 300, 64, 300)
    assert placement.snap(ALL, 1920 - 43, 500, far) == (MAIN, Edge.RIGHT)
    assert placement.snap(ALL, 1920 - 44, 500, far) == (MAIN, None)


def test_only_the_long_sides_of_a_strip_dock_by_themselves():
    held_at_its_left_end = Rect(1190, 400, 730, 64)
    assert placement.snap(ALL, 1210, 430, held_at_its_left_end) == (MAIN, None)
    assert placement.snap(ALL, 1880, 430, held_at_its_left_end) == (MAIN, Edge.RIGHT)  # the pointer counts everywhere
    assert placement.snap(ALL, 1210, 74, Rect(1190, 12, 730, 64)) == (MAIN, Edge.TOP)
    assert placement.snap(ALL, 1210, 958, Rect(1190, 956, 730, 64)) == (MAIN, Edge.BOTTOM)
    held_at_its_top = Rect(900, 490, 64, 542)
    assert placement.snap(ALL, 930, 520, held_at_its_top) == (MAIN, None)
    assert placement.snap(ALL, 930, 520, held_at_its_top, (MAIN, Edge.BOTTOM)) == (MAIN, None)


def test_strip_stays_on_its_edge_in_a_corner_until_it_is_pulled_away():
    strip = Rect(1856, 0, 64, 542)  # held at 30, 30
    assert placement.snap(ALL, 1886, 5, strip, (MAIN, Edge.RIGHT)) == (MAIN, Edge.RIGHT)
    assert placement.snap(ALL, 1886, 5, strip) == (MAIN, Edge.TOP)
    pulled = Rect(1800, 0, 64, 542)
    assert placement.snap(ALL, 1830, 30, pulled, (MAIN, Edge.RIGHT)) == (MAIN, Edge.TOP)
    assert placement.snap(ALL, 1890, 5, strip, (MAIN, Edge.TOP)) == (MAIN, Edge.TOP)


def test_an_edge_of_another_display_is_not_the_current_one():
    assert placement.snap(ALL, 20, 500, Rect(-10, 300, 64, 300), (LEFT, Edge.RIGHT)) == (MAIN, Edge.LEFT)


def test_strip_as_long_as_the_display_can_float():
    assert placement.snap(ALL, 900, 500, Rect(880, 5, 64, 1020)) == (MAIN, None)
    assert placement.snap(ALL, 900, 20, Rect(880, 5, 64, 1020)) == (MAIN, Edge.TOP)


def test_highlight_is_where_the_strip_will_be():
    strip = Rect(100, 50, 64, 542)
    assert placement.highlight(strip, Edge.RIGHT) == Rect(159, 50, 5, 542)
    assert placement.highlight(strip, Edge.LEFT) == Rect(100, 50, 5, 542)
    strip = Rect(100, 50, 730, 64)
    assert placement.highlight(strip, Edge.BOTTOM) == Rect(100, 109, 730, 5)
    assert placement.highlight(strip, Edge.TOP) == Rect(100, 50, 730, 5)


# --- displays and sizes -----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("at", "expected"),
    [
        ((100, 50), (-1607, -250)),
        ((-900, -900), (-1707, -300)),
        ((99999, 99999), (-64, 612 - 542)),
    ],
)
def test_floating_strip_stays_reachable(at, expected):
    r = placement.float_at(LEFT, *at, 64, 542)
    assert (r.x, r.y) == expected


def test_strip_larger_than_the_display_shows_its_beginning():
    r = placement.float_at(LEFT, 5, 5, 64, 5000)
    assert r.y == LEFT.work.y


def test_missing_display_falls_back_to_the_main_one_and_returns():
    assert placement.find_display(ALL, "left") is LEFT
    assert placement.find_display((MAIN, ABOVE), "left") is MAIN
    assert placement.find_display((ABOVE, MAIN), "") is MAIN
    assert placement.find_display((ABOVE, LEFT), "gone") is ABOVE


def test_identity_of_displays():
    assert placement.identify("Dell Inc.", "U3818DW", "97F8 ", "DISPLAY1") == "Dell Inc./U3818DW/97F8"
    assert placement.identify("Dell Inc.", "U3818DW", "", "UID1") == "Dell Inc./U3818DW @ UID1"
    assert placement.identify("Dell Inc.", "U3818DW", "0000", "UID1") == "Dell Inc./U3818DW @ UID1"
    assert placement.identify("Generic", "", "", "UID1") == "UID1"
    twins = [(Display("same", d.area, d.work), f"UID{i}") for i, d in enumerate((LEFT, ABOVE), 1)]
    assert [d.identity for d in placement.unique([*twins, (MAIN, "UID3")])] == ["same @ UID1", "same @ UID2", "main"]


def test_a_display_is_found_again_when_a_twin_comes_or_goes():
    one, two = (Display(f"Dell/U38 @ {n}", d.area, d.work) for n, d in (("1", LEFT), ("2", ABOVE)))
    assert placement.find_display((MAIN, one, two), "Dell/U38 @ 2") is two
    assert placement.find_display((MAIN, one, two), "Dell/U38") is one  # saved while its serial number was unique
    alone = Display("Dell/U38", LEFT.area, LEFT.work)
    assert placement.find_display((MAIN, alone), "Dell/U38 @ 2") is alone
    assert placement.find_display((MAIN, two), "Dell/U38 @ 1") is two  # plugged in elsewhere
    assert placement.find_display((MAIN, two), "Dell/U3") is MAIN
    assert placement.match_display((MAIN, two), "gone") is None
    assert placement.match_display((MAIN, two), "") is None


def fit(room):
    lengths = [68, 157, 281, 316, 360, 459, 542]
    return placement.fit(lambda n: lengths[n - 1], 7, room)


def test_strip_shrinks_to_three_quarters_and_then_leaves_gadgets_out():
    assert fit(1032) == (7, 1)
    assert fit(558) == (7, 1)
    count, scale = fit(500)
    assert (count, round(scale, 3)) == (7, round(484 / 542, 3))
    count, scale = fit(0.75 * 542 + 16 - 1)
    assert count == 6
    assert scale == pytest.approx((0.75 * 542 - 1) / 459)
    assert fit(20) == (1, 0.75)


def test_toolbar_is_outside_the_strip_on_the_side_with_room():
    strip = placement.dock(MAIN.work, Edge.RIGHT, 64, 542, 0.5)
    r = placement.place_toolbar(strip, 32, 84, MAIN.work, True)
    assert (r.right, r.y) == (strip.x - 2, strip.y + 4)
    strip = placement.dock(LEFT.work, Edge.LEFT, 64, 542, 0.5)
    assert placement.place_toolbar(strip, 32, 84, LEFT.work, True).x == strip.right + 2
    strip = placement.dock(MAIN.work, Edge.BOTTOM, 730, 64, 0.5)
    assert placement.place_toolbar(strip, 84, 32, MAIN.work, False).bottom == strip.y - 2
    strip = placement.dock(ABOVE.work, Edge.TOP, 730, 64, 0.5)
    assert placement.place_toolbar(strip, 84, 32, ABOVE.work, False).y == strip.bottom + 2


@pytest.mark.parametrize("display", ALL)
@pytest.mark.parametrize("edge", EDGES)
@pytest.mark.parametrize("along", [0, 0.5, 1])
@pytest.mark.parametrize("offset", [8, 73, 300, 460])
@pytest.mark.parametrize("size", [(190, 60), (238, 230), (300, 400)])
def test_flyout_covers_neither_toolbar_nor_strip(display, edge, along, offset, size):
    vertical = placement.is_vertical(edge)
    strip = placement.dock(display.work, edge, *((64, 542) if vertical else (730, 64)), along)
    toolbar = placement.place_toolbar(strip, *((32, 110) if vertical else (110, 32)), display.work, vertical)
    gadget = Rect(strip.x + 6, strip.y + offset, 52, 60) if vertical else Rect(strip.x + offset, strip.y + 6, 60, 52)
    r = placement.place_flyout(gadget, *size, toolbar, display.work, vertical)
    assert not r.overlaps(toolbar)
    assert not r.overlaps(strip)
    assert r.x >= display.work.x
    assert r.y >= display.work.y
    assert r.right <= display.work.right
    assert r.bottom <= display.work.bottom
