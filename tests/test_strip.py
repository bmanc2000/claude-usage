"""The strip, its toolbar and its flyout, on Qt's offscreen platform, with a design of its own."""

from dataclasses import replace

import pytest
from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QImage, QMouseEvent, QPainter
from PySide6.QtWidgets import QApplication

from claude_usage.details import Details, Row, Table
from claude_usage.placement import Display, Edge, Rect
from claude_usage.ui import designs, flyout, toolbar
from claude_usage.ui.designs.base import (
    Arc,
    Box,
    Circle,
    Drawing,
    Line,
    Path,
    Text,
    Zone,
    bar,
    head,
    paint,
    separate_panes,
)
from claude_usage.ui.flyout import Flyout, draw_details, wrap
from claude_usage.ui.state import Design, Layer, StripState, Theme
from claude_usage.ui.strip import Strip
from claude_usage.ui.theme import text_width
from claude_usage.ui.toolbar import Toolbar
from claude_usage.win32.messages import Event

MAIN = Display("main", Rect(0, 0, 1600, 900), Rect(0, 0, 1600, 860), primary=True)
SECOND = Display("second", Rect(1600, 0, 1200, 800), Rect(1600, 0, 1200, 800))
SIZES = {"five": 60, "week": 100, "today": 140, "days": 180}  # lengths
LENGTH = sum(SIZES.values()) + 4 * 12 + 3 * 6  # upright and flat: 546
LEFT_BUTTON = Qt.MouseButton.LeftButton


class FakeDesign:
    """Panes 64 thick. The view is a dictionary of texts by gadget; one without a text is not shown."""

    thickness = 64

    def gadgets(self, view, state):
        return tuple(g for g in SIZES if g in view)

    def draw(self, gadget, vertical, view, state):
        length, text = SIZES[gadget], view[gadget]
        if text is None:
            return None
        width, height = (52, length) if vertical else (length, 52)
        zones = tuple(Zone(i * 20, 20, 20, 30, f"day{i}") for i in range(2)) if gadget == "days" else ()
        return Drawing(width, height, tuple(head(width, gadget, text)), zones)

    def arrange(self, drawings, vertical):
        return separate_panes(drawings, vertical, 6, lambda _g: 8)


VIEW = dict.fromkeys(SIZES, "1%")


class Desk:
    def __init__(self):
        self.displays = [MAIN, SECOND]
        self.dropped, self.pointed, self.clicked = [], [], []
        self.strip = Strip(lambda: tuple(self.displays), lambda _name: FakeDesign())
        self.strip.dropped.connect(self.dropped.append)
        self.strip.pointed_at.connect(lambda *a: self.pointed.append(a))
        self.strip.clicked.connect(lambda *a: self.clicked.append(a))

    def start(self, view=VIEW, **state):
        self.strip.set_state(StripState(**state))
        self.strip.show_view(view)
        self.strip.show()

    @property
    def rect(self):
        return self.strip.geometry().getRect()

    @property
    def guide(self):
        return self.strip.guide.geometry().getRect() if self.strip.guide.isVisible() else None

    def grab(self, x, y):
        self.strip.press(QPointF(self.strip.pos() + QPoint(x, y)))

    def to(self, x, y):
        self.strip.drag(QPointF(x, y))

    def drop(self, x, y):
        """Let go, and check that the strip lands where the guide was."""
        self.to(x, y)
        guide = self.guide
        self.strip.release(QPointF(x, y))
        assert self.guide is None
        assert self.dropped[-1] == self.strip.state
        if guide is not None:
            x, y, width, height = self.rect
            assert guide[2:] in ((5, height), (width, 5))
            assert x <= guide[0] <= guide[0] + guide[2] <= x + width
            assert y <= guide[1] <= guide[1] + guide[3] <= y + height


@pytest.fixture
def desk(qtbot):
    d = Desk()
    yield d
    d.strip.close()


def hover(widget, position, held=Qt.MouseButton.NoButton):
    """Moves the pointer. qtbot.mouseMove moves the PC's own, which only works on Qt's 800 x 800 offscreen display."""
    at, none = QPointF(position), Qt.MouseButton.NoButton
    event = QMouseEvent(QEvent.Type.MouseMove, at, widget.mapToGlobal(at), none, held, Qt.KeyboardModifier.NoModifier)
    QApplication.sendEvent(widget, event)


def picture(widget):
    image = QImage(widget.size(), QImage.Format.Format_ARGB32)
    image.fill(0)
    widget.render(image, QPoint(), widget.rect(), widget.RenderFlag(0))
    return image


# --- place and size ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("state", "rect"),
    [
        ({}, (1536, 0, 64, LENGTH)),
        ({"along": 1.0}, (1536, 860 - LENGTH, 64, LENGTH)),
        ({"edge": Edge.LEFT, "along": 0.5}, (0, (860 - LENGTH) // 2, 64, LENGTH)),
        ({"edge": Edge.TOP, "along": 1.0}, (1600 - LENGTH, 0, LENGTH, 64)),
        ({"edge": Edge.BOTTOM, "display": "second"}, (1600, 736, LENGTH, 64)),
        ({"edge": Edge.FLOAT, "display": "second", "x": 100, "y": 50}, (1700, 50, 64, LENGTH)),
    ],
)
def test_strip_is_where_its_state_says(desk, state, rect):
    desk.start(**state)
    assert desk.rect == rect
    assert desk.strip.windowFlags() & Qt.WindowType.WindowDoesNotAcceptFocus


def test_place_survives_changes_of_displays_and_content(desk):
    desk.start(display="second", along=1.0)
    bottom = 800 - LENGTH
    assert desk.strip.y() == bottom
    desk.displays = [MAIN]
    desk.strip.refit()
    assert desk.rect[:2] == (1536, 860 - LENGTH)
    desk.displays = []  # for a moment while displays change
    desk.strip.refit()
    assert desk.rect[:2] == (1536, 860 - LENGTH)
    desk.displays = [MAIN, replace(SECOND, work=Rect(1600, 0, 1200, 760))]
    desk.strip.refit()
    assert desk.rect[:2] == (2736, 760 - LENGTH)
    desk.strip.show_view(VIEW | {"today": None})
    assert desk.strip.height() == LENGTH - 140 - 18
    assert desk.strip.geometry().bottom() == 759
    assert desk.dropped == []


def test_floating_strip_whose_display_is_gone_stays_reachable(desk):
    desk.start(display="second", edge=Edge.FLOAT, x=1180, y=700)
    assert desk.strip.geometry().bottomRight().toTuple() == (2799, 799)
    desk.displays = [MAIN]
    desk.strip.refit()
    assert 0 <= desk.strip.x() <= 1600 - 64


def test_short_display_scales_the_strip_and_then_leaves_gadgets_out(desk):
    desk.displays = [Display("small", Rect(0, 0, 800, 480), Rect(0, 0, 800, 480), True)]
    desk.start()
    assert desk.strip.scale == pytest.approx(464 / LENGTH)
    assert desk.strip.height() == 464
    assert desk.strip.left_out == ()
    desk.displays = [Display("tiny", Rect(0, 0, 800, 400), Rect(0, 0, 800, 400), True)]
    desk.strip.refit()
    assert desk.strip.left_out == ("days",)
    assert desk.strip.height() <= 384


def test_strip_that_windows_resized_is_put_back(desk, qtbot):
    """Moving to a display with other scaling makes Windows resize it once more."""
    desk.start()
    before = desk.strip.geometry()
    desk.strip.resize(96, 813)
    qtbot.waitUntil(lambda: desk.strip.geometry() == before, timeout=1000)
    refits = []
    desk.strip.refit = lambda: refits.append(1)
    for i in range(10):  # and if Windows insists, that is the end of it
        desk.strip.resize(100 + i, 813)
        qtbot.wait(2)
    assert len(refits) <= 3


def test_appearance(desk):
    desk.start(theme=Theme.LIGHT, layer=Layer.BEHIND)
    desk.strip.set_glass(0.3, False)
    assert (desk.strip.theme, desk.strip.opacity) == (Theme.LIGHT, 0.3)
    assert (desk.strip.backing.on_top, desk.strip.backing.wanted) == (False, False)
    desk.strip.set_state(StripState())
    assert (desk.strip.theme, desk.strip.opacity) == (Theme.DARK, 0.3)
    assert (desk.strip.backing.on_top, desk.strip.backing.wanted) == (True, False)


def test_a_design_that_is_not_there_yet(monkeypatch):
    monkeypatch.setattr(designs, "DESIGNS", {})
    with pytest.raises(KeyError):
        designs.get_design(Design.WIDE)


# --- gadgets ----------------------------------------------------------------------------------


def test_only_changed_gadgets_are_repainted(desk, monkeypatch):
    desk.start()
    updated = []
    monkeypatch.setattr(desk.strip, "update", lambda *a: updated.append(a))
    desk.strip.show_view(dict(VIEW))
    assert updated == []
    desk.strip.show_view(VIEW | {"week": "2%"})
    assert updated == [(desk.strip.gadget_rect("week").adjusted(-2, -2, 2, 2),)]


def test_pointing_and_clicking(desk, qtbot):
    desk.start()
    days = desk.strip.gadget_rect("days").topLeft()
    second = days + QPoint(6 + 25, 6 + 25)
    hover(desk.strip, days + QPoint(10, 10))
    hover(desk.strip, second)
    hover(desk.strip, desk.strip.gadget_rect("week").bottomLeft() + QPoint(3, 3))
    assert desk.pointed == [("days", ""), ("days", "day1"), (None, "")]
    qtbot.mouseClick(desk.strip, LEFT_BUTTON, pos=second)
    qtbot.mouseClick(desk.strip, LEFT_BUTTON, pos=desk.strip.gadget_rect("five").center())
    qtbot.mouseClick(desk.strip, LEFT_BUTTON, pos=QPoint(10, 74))  # between two gadgets
    assert desk.clicked == [("days", "day1"), ("five", "")]


def test_zones_are_right_on_a_scaled_strip(desk):
    desk.displays = [Display("small", Rect(0, 0, 800, 480), Rect(0, 0, 800, 480), True)]
    desk.start()
    place = next(p for p in desk.strip.layout_.places if p.gadget == "days")
    x, y = (place.x + 6 + 21) * desk.strip.scale, (place.y + 6 + 48) * desk.strip.scale
    assert desk.strip.zone_at(QPointF(x, y)) == ("days", "day1")


def test_zone_under_the_pointer_is_marked(desk):
    desk.start()
    at = desk.strip.gadget_rect("days").topLeft() + QPoint(6 + 30, 6 + 40)
    before = picture(desk.strip)
    hover(desk.strip, at)
    marked = picture(desk.strip)
    assert marked.pixelColor(at) != before.pixelColor(at)
    assert marked.pixelColor(at - QPoint(20, 0)) == before.pixelColor(at - QPoint(20, 0))
    QApplication.sendEvent(desk.strip, QEvent(QEvent.Type.Leave))
    assert picture(desk.strip) == before


# --- dragging ---------------------------------------------------------------------------------


def test_small_movement_is_a_click_not_a_drag(desk):
    desk.start()
    desk.grab(30, 30)
    desk.to(1536 + 33, 33)
    assert not desk.strip.dragging
    desk.strip.release(QPointF(1569, 33))
    assert desk.dropped == []
    assert desk.rect[:2] == (1536, 0)


@pytest.mark.parametrize("edge", [Edge.LEFT, Edge.RIGHT, Edge.TOP, Edge.BOTTOM])
def test_docked_strip_slides_with_the_pointer_and_stops_anywhere(desk, edge):
    desk.start(edge=edge)
    start = desk.strip.pos()
    upright = desk.strip.vertical
    desk.grab(30, 30)
    for offset in (7, 100, 101, 233, 500, 1500, 60):
        aside = 6
        step = QPoint(aside, offset) if upright else QPoint(offset, aside)
        desk.to(*(start + QPoint(30, 30) + step).toTuple())
        room = (860 if upright else 1600) - LENGTH
        moved = min(offset, room)
        assert desk.strip.pos() == start + (QPoint(0, moved) if upright else QPoint(moved, 0))
        guide = desk.strip.guide.geometry()
        assert (guide.top() if upright else guide.left()) == moved
        assert (guide.height() if upright else guide.width()) == LENGTH
    at = desk.strip.geometry()
    desk.drop(*(start + QPoint(30, 30) + step).toTuple())
    assert desk.strip.geometry() == at
    assert desk.dropped[-1].edge is edge


def test_corner_belongs_to_the_edge_the_strip_slides_along(desk):
    desk.start(along=0.5)
    y = desk.strip.y()
    desk.grab(30, 30)
    desk.to(1566, y - 50)
    desk.to(1566, 5)
    assert desk.rect == (1536, 0, 64, LENGTH)
    assert desk.guide == (1595, 0, 5, LENGTH)
    desk.to(1500, 30)  # pulled away
    assert desk.guide[1] == 0
    assert desk.guide[2:] == (LENGTH, 5)
    assert desk.rect == (1470, 0, 64, LENGTH)  # follows the pointer
    desk.to(1566, 5)  # and back: now the top is the current one
    assert desk.guide[2:] == (LENGTH, 5)
    desk.drop(1566, 5)
    assert desk.dropped[-1].edge is Edge.TOP
    assert desk.dropped[-1].along == 1


def test_turning_keeps_the_same_part_under_the_pointer(desk):
    desk.start(along=0.5)
    desk.grab(30, LENGTH // 4)
    desk.drop(800, 20)
    assert desk.strip.state.edge is Edge.TOP
    assert desk.strip.size().toTuple() == (LENGTH, 64)
    assert 800 - desk.strip.x() == pytest.approx(LENGTH / 4, abs=1)
    desk.grab(LENGTH // 2, 30)
    desk.drop(10, 420)
    assert desk.strip.state.edge is Edge.LEFT
    assert 420 - desk.strip.y() == pytest.approx(LENGTH / 2, abs=1)


@pytest.mark.parametrize("grabbed", [QPoint(500, 30), QPoint(20, 30)])
def test_flat_strip_dropped_to_float_stays_under_the_pointer(desk, grabbed):
    desk.start(edge=Edge.TOP)
    desk.grab(*grabbed.toTuple())
    desk.drop(800, 430)
    assert desk.dropped[-1].edge is Edge.FLOAT
    assert desk.strip.size().toTuple() == (64, LENGTH)
    assert desk.strip.geometry().contains(QPoint(800, 430))


def test_flat_strip_held_at_one_end_does_not_dock_sideways(desk):
    desk.start(edge=Edge.TOP)
    desk.grab(20, 30)
    desk.drop(1600 - LENGTH + 40, 430)  # its other end is past the right edge
    assert desk.dropped[-1].edge is Edge.FLOAT


def test_dropping_away_from_edges_floats_and_remembers_the_place(desk):
    desk.start(along=0.5)
    desk.grab(30, 30)
    desk.to(2000, 100)
    assert desk.guide is None
    desk.drop(2000, 100)
    saved = desk.dropped[-1]
    assert (saved.display, saved.edge, saved.x, saved.y) == ("second", Edge.FLOAT, 370, 70)
    assert desk.strip.pos() == QPoint(1970, 70)


def test_moving_across_the_edge_two_displays_share(desk):
    desk.start(along=0.5)
    y = desk.strip.y() + 30
    desk.grab(30, 30)
    seen = []
    desk.to(1572, y)  # past the threshold
    for x in range(1566, 1700):
        desk.to(x, y)
        place = desk.strip.x(), desk.strip._snapped and (desk.strip._snapped[0].identity, str(desk.strip._snapped[1]))
        if not seen or seen[-1] != place:
            seen.append(place)
    assert seen[0] == (1536, ("main", "right"))
    assert seen[1] == (1600, ("second", "left"))
    assert seen[2] == (1614, None)
    assert seen[-1] == (1669, None)
    for x in range(1700, 1560, -1):
        desk.to(x, y)
    assert desk.strip.x() == 1536
    desk.drop(1561, y)
    assert desk.dropped[-1].display == "main"


def test_drag_ends_on_a_display_with_another_scale(desk):
    small = Display("small", Rect(1600, 0, 700, 480), Rect(1600, 0, 700, 480), pixels=2)
    desk.displays = [MAIN, small]
    desk.start(along=0.5)
    desk.grab(30, LENGTH // 2)
    desk.to(2280, 240)
    assert desk.guide == (2295, 8, 5, 464)
    desk.drop(2280, 240)
    assert desk.rect[1:2] + desk.rect[3:] == (8, 464)


def test_lost_mouse_button_puts_the_strip_back(desk):
    desk.start(along=0.5)
    before = desk.strip.geometry()
    desk.grab(30, 30)
    desk.to(5, 200)
    desk.strip.cancel_drag()
    assert desk.strip.geometry() == before
    assert desk.guide is None
    assert desk.dropped == []


@pytest.mark.parametrize("event", [Event.MOUSE_LOST, Event.LOCKED])
def test_drag_ends_when_the_mouse_goes_elsewhere(desk, qtbot, monkeypatch, event):
    monkeypatch.setattr("claude_usage.ui.glass.messages.has_mouse", lambda: False)
    monkeypatch.setattr("claude_usage.ui.glass.messages.read_event", lambda _m: event)
    desk.start()
    before = desk.strip.pos()
    desk.grab(30, 30)
    desk.to(700, 200)
    desk.strip.nativeEvent(b"", 0)
    qtbot.waitUntil(lambda: not desk.strip.dragging, timeout=1000)
    assert desk.strip.pos() == before
    assert desk.dropped == []


def test_drag_goes_on_while_a_window_has_the_mouse(desk, qtbot, monkeypatch):
    monkeypatch.setattr("claude_usage.ui.glass.messages.has_mouse", lambda: True)
    monkeypatch.setattr("claude_usage.ui.glass.messages.read_event", lambda _m: Event.MOUSE_LOST)
    desk.start()
    desk.grab(30, 30)
    desk.to(700, 200)
    desk.strip.nativeEvent(b"", 0)
    qtbot.wait(120)
    assert desk.strip.dragging


def test_changes_during_a_drag_wait_for_the_drop(desk, caplog):
    desk.start(along=0.5)
    desk.grab(30, 30)
    desk.to(700, 200)
    at = desk.strip.geometry()
    desk.strip.show_view(VIEW | {"today": None, "week": "9%"})
    desk.strip.set_state(StripState(edge=Edge.TOP))
    assert desk.strip.geometry() == at
    assert desk.strip.vertical
    picture(desk.strip)
    desk.drop(1590, 300)
    assert desk.strip.height() == LENGTH - 140 - 18
    assert "failed" not in caplog.text


def test_display_that_goes_during_a_drag(desk):
    desk.start(display="second", along=0.5)
    desk.grab(30, 30)
    desk.to(2000, 200)
    desk.displays = [MAIN]
    desk.strip.refit()
    assert desk.strip.dragging
    desk.drop(2000, 200)
    assert desk.dropped[-1].display == "main"
    assert desk.strip.geometry().right() == 1599


def test_hiding_during_a_drag_ends_it(desk):
    desk.start()
    desk.grab(30, 30)
    desk.to(5, 300)
    desk.strip.hide()
    assert not desk.strip.dragging
    assert desk.guide is None


def test_dragging_with_the_mouse(desk, qtbot):
    desk.start()
    qtbot.mousePress(desk.strip, LEFT_BUTTON, pos=QPoint(30, 30))
    hover(desk.strip, QPoint(-600, 200), LEFT_BUTTON)
    assert desk.strip.dragging
    qtbot.mouseRelease(desk.strip, LEFT_BUTTON, pos=QPoint(30, 30))
    assert not desk.strip.dragging
    assert desk.dropped[-1].edge is Edge.FLOAT
    assert desk.clicked == []


# --- painting ---------------------------------------------------------------------------------


@pytest.mark.parametrize("theme", Theme)
def test_every_shape_paints(qapp, theme):
    names = ("ink", "dim", "track", "edge", "load", "in", "out", "hot", "warn", "mark", "tint")
    shapes = [
        *(Box(i, 0, 1, 5, name) for i, name in enumerate(names)),
        Circle(20, 20, 5, "hot"),
        Circle(20, 20, 5, "hot", 1),
        Line(0, 0, 9, 9, "ink", 2, round=True),
        Path(((0, 0), (5, 5), (9, 0)), "in"),
        Path(((0, 0), (5, 5), (9, 0)), "in", line=1),
        Text(0, 30, "a", lead="W ", lead_color="out", align="center"),
        *bar(0, 40, 50, 5, 0.5, "warn"),
    ]
    image = QImage(60, 60, QImage.Format.Format_ARGB32)
    image.fill(0)
    p = QPainter(image)
    paint(p, shapes, theme)
    p.end()
    assert len({image.pixel(x, y) for x in range(60) for y in range(60)}) > 10


@pytest.mark.parametrize(("round_ends", "covered"), [(True, True), (False, False)])
def test_ends_of_an_arc(qapp, round_ends, covered):
    image = QImage(60, 60, QImage.Format.Format_ARGB32)
    image.fill(0)
    p = QPainter(image)
    paint(p, [Arc(30, 30, 20, 0, 90, "ink", 10, round_ends)], Theme.DARK)
    p.end()
    assert image.pixelColor(44, 16).alpha() == 255  # halfway
    assert bool(image.pixelColor(27, 10).alpha()) == covered  # just before the start


def test_bar():
    assert len(bar(0, 0, 50, 5, None)) == 1
    assert [bar(0, 0, 50, 5, share)[1].width for share in (0, 0.5, 1, 1.7)] == [5, 25, 50, 50]


# --- toolbar ----------------------------------------------------------------------------------


@pytest.fixture
def buttons(qtbot):
    w = Toolbar()
    qtbot.addWidget(w)
    w.show()
    yield w
    w.close()


def test_toolbar_has_four_buttons_with_tips(buttons, qtbot):
    assert buttons.size().toTuple() == (32, 110)
    names = (toolbar.GRIP, toolbar.LAYER, toolbar.REFRESH, toolbar.MENU)
    tips = []
    for name in names:
        hover(buttons, buttons.button_rect(name).center())
        tips.append(buttons.toolTip())
    assert tips == ["Drag to move", "Layer: On top of windows", "Refresh now", "Menu"]
    buttons.set_layer(Layer.BEHIND)
    hover(buttons, buttons.button_rect(toolbar.LAYER).center())
    assert buttons.toolTip() == "Layer: Behind windows"
    clicked = []
    buttons.clicked.connect(clicked.append)
    for name in names:
        qtbot.mouseClick(buttons, LEFT_BUTTON, pos=buttons.button_rect(name).center().toPoint())
    assert clicked == ["layer", "refresh", "menu"]
    buttons.set_vertical(False)
    assert buttons.size().toTuple() == (110, 32)


def test_every_icon_paints(buttons):
    image = picture(buttons)
    for name in (toolbar.GRIP, toolbar.LAYER, toolbar.REFRESH, toolbar.MENU):
        r = buttons.button_rect(name).toRect()
        assert len({image.pixel(x, y) for x in range(r.left(), r.right()) for y in range(r.top(), r.bottom())}) > 5


def test_grip_drags_the_strip(desk, buttons, qtbot):
    desk.start(along=0.5)
    buttons.grip_pressed.connect(desk.strip.press)
    buttons.grip_moved.connect(desk.strip.drag)
    buttons.grip_released.connect(desk.strip.release)
    buttons.grip_lost.connect(desk.strip.mouse_lost)
    before = desk.strip.pos()
    buttons.move(before + QPoint(-34, 4))
    grip = buttons.button_rect(toolbar.GRIP).center().toPoint()
    qtbot.mousePress(buttons, LEFT_BUTTON, pos=grip)
    hover(buttons, grip + QPoint(0, 60), LEFT_BUTTON)
    assert desk.strip.pos() == before + QPoint(0, 60)
    buttons.mouse_lost()
    assert desk.strip.pos() == before
    assert not desk.strip.dragging


# --- flyout -----------------------------------------------------------------------------------

DETAILS = Details(
    "Today",
    Table(
        (
            Row(("Input", "11K", "$0.04"), "load"),
            Row(("Cache read", "49.0M", "$9.80"), "in"),
            Row(("Total", "52.0M", "$44.27"), total=True),
        ),
        ("", "Tokens", "Cost"),
    ),
)


def texts(drawing):
    return {s.text: s for s in drawing.shapes if isinstance(s, Text)}


def test_details_table(qapp):
    drawing = draw_details(DETAILS)
    found = texts(drawing)
    assert found["Today"].weight == found["Total"].weight == 600
    assert found["Tokens"].color == "dim"
    assert found["11K"].x == found["49.0M"].x == found["Tokens"].x
    assert found["Total"].x == 14
    assert found["Input"].x == 14 + 15  # past its color
    swatches = [s for s in drawing.shapes if isinstance(s, Box) and s.width == 8]
    assert [s.color for s in swatches] == ["load", "in"]
    (rule,) = [s for s in drawing.shapes if isinstance(s, Box) and s.height == 1]
    assert found["49.0M"].y < rule.y < found["Total"].y
    assert drawing.width == rule.width + 28


def test_second_table_and_footnote(qapp):
    note = "At API list prices, not what a subscription charges. " * 3
    more = replace(DETAILS, second=Table((Row(("Opus", "50M")),)), footnote=note)
    drawing = draw_details(more)
    found = texts(drawing)
    assert found["Opus"].y > found["Total"].y
    lines = [t for t in found.values() if t.color == "dim" and t.y > found["Opus"].y]
    assert len(lines) > 1
    assert " ".join(t.text for t in lines) == note.strip()
    assert all(t.width <= 330 for t in lines)
    assert drawing.height > draw_details(DETAILS).height
    assert drawing.width == max(draw_details(DETAILS).width, 28 + max(t.width for t in lines))


def test_wrapping(qapp):
    assert wrap("", 100) == []
    assert wrap("one\ntwo", 1000) == ["one", "two"]
    assert wrap("a " + "w" * 90 + " b", 50) == ["a", "w" * 90, "b"]
    assert text_width("a", 13) > 0


def test_rows_of_different_length_and_no_table(qapp):
    assert texts(draw_details(Details("t", Table((Row(("a",)), Row(("b", "c")))))))["c"]
    assert set(texts(draw_details(Details("t", footnote="No tokens")))) == {"t", "No tokens"}


def test_flyout_does_not_get_narrower_while_open(qtbot):
    fly = Flyout()
    qtbot.addWidget(fly)
    fly.show_details(DETAILS)
    fly.show()
    width = fly.width()
    picture(fly)
    fly.show_details(Details("t"))
    assert fly.width() == width
    assert fly.height() == round(2 * 12 + flyout._LINE)
    fly.hide()
    fly.show_details(Details("tt"))
    assert fly.width() < width
    fly.close()
