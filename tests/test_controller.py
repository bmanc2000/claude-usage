"""What appears when, and what the user's actions change. Runs on Qt's offscreen platform."""

from datetime import timedelta

import pytest
from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import QApplication, QMenu

from claude_usage.placement import Display, Edge, Rect
from claude_usage.ui import toolbar
from claude_usage.ui.controller import StripController
from claude_usage.ui.designs import DESIGNS
from claude_usage.ui.designs.base import Circle
from claude_usage.ui.menu import StripMenu
from claude_usage.ui.state import Design, Layer, Measure, StripState, Theme
from claude_usage.win32.zorder import FullScreen
from tests.sample import TODAY, limit, usage, view

MAIN = Display("main", Rect(0, 0, 1600, 900), Rect(0, 0, 1600, 860), primary=True)
SECOND = Display("second", Rect(1600, 0, 1200, 800), Rect(1600, 0, 1200, 800))
MOVIE = FullScreen("Player", 5, (0, 0, 1600, 900), 0)
LEFT_BUTTON = Qt.MouseButton.LeftButton


class Desk:
    def __init__(self, state):
        self.displays = [MAIN, SECOND]
        self.full_screen, self.unchanged = None, True
        self.saved, self.signals = [], []
        self.c = StripController(
            state,
            self.saved.append,
            lambda: tuple(self.displays),
            full_screen_beside=lambda _hwnd: self.full_screen,
            unchanged=lambda _found: self.unchanged,
        )
        self.c.refresh_requested.connect(lambda: self.signals.append("refresh"))
        self.c.settings_requested.connect(lambda: self.signals.append("settings"))

    def point_at(self, gadget, x=10, y=5):
        """Move the pointer to a place in a gadget."""
        self.hover(self.c.strip.gadget_rect(gadget).topLeft() + QPoint(x, y))

    def hover(self, position):
        at, none = QPointF(position), Qt.MouseButton.NoButton
        strip = self.c.strip
        event = QMouseEvent(QEvent.Type.MouseMove, at, strip.mapToGlobal(at), none, none, Qt.KeyboardModifier(0))
        QApplication.sendEvent(strip, event)

    def leave(self):
        QApplication.sendEvent(self.c.strip, QEvent(QEvent.Type.Leave))

    def press_button(self, name, qtbot):
        qtbot.mouseClick(self.c.toolbar, LEFT_BUTTON, pos=self.c.toolbar.button_rect(name).center().toPoint())

    @property
    def open(self):
        return self.c.toolbar.isVisible(), self.c.flyout.isVisible()


@pytest.fixture
def make(qtbot):
    desks = []

    def start(shown=True, **state):
        desk = Desk(StripState(**state))
        desks.append(desk)
        desk.c.show_view(view(days=[usage()] * 20))
        desk.c.set_shown(shown)
        return desk

    yield start
    for desk in desks:
        desk.c.close()


# --- toolbar and flyout -----------------------------------------------------------------------


@pytest.mark.parametrize("edge", Edge)
def test_hover_shows_toolbar_and_details_beside_the_strip(make, edge):
    desk = make(edge=edge, along=0.5, x=300, y=100)
    assert desk.open == (False, False)
    desk.point_at("today")
    assert desk.open == (True, True)
    strip, bar, fly = (w.geometry() for w in (desk.c.strip, desk.c.toolbar, desk.c.flyout))
    assert not strip.intersects(bar)
    assert not strip.intersects(fly)
    assert not bar.intersects(fly)
    upright = edge not in (Edge.TOP, Edge.BOTTOM)
    assert (bar.height() > bar.width()) is upright


def test_they_go_a_little_after_the_pointer(make, qtbot):
    desk = make()
    desk.point_at("today")
    desk.leave()
    assert desk.open == (True, True)
    qtbot.wait(100)
    desk.c.flyout.entered.emit()  # the pointer is on it now
    desk.c.toolbar.entered.emit()
    qtbot.wait(500)
    assert desk.open == (True, True)
    desk.c.flyout.left.emit()
    qtbot.waitUntil(lambda: desk.open == (True, False), timeout=1000)  # the flyout goes first
    qtbot.waitUntil(lambda: desk.open == (False, False), timeout=1000)


def test_days_of_the_chart_change_the_details_without_closing_them(make, monkeypatch):
    desk = make()
    desk.point_at("days")
    fly = desk.c.flyout
    said, hidden = [], []
    monkeypatch.setattr(fly, "show_details", lambda d: said.append(d.title))
    monkeypatch.setattr(fly, "hide", lambda: hidden.append(1))
    for x in range(52):
        desk.point_at("days", x, 40)
    assert len(said) == 14
    assert said[-1] == "Thu, Dec 24"
    assert hidden == []
    desk.point_at("days")
    assert said[-1] == "Last 14 days"
    desk.point_at("today")
    assert hidden
    assert said[-1] == "Today"


def test_between_gadgets_the_details_stay(make):
    desk = make()
    desk.point_at("five_hour")
    desk.hover(desk.c.strip.gadget_rect("five_hour").bottomLeft() + QPoint(5, 6))
    assert desk.open == (True, True)


def test_open_details_follow_the_numbers(make):
    limits = [limit(), limit("seven_day"), limit("seven_day_opus", 40.0)]
    desk = make()
    desk.c.show_view(view(limits))
    desk.point_at("seven_day_opus")
    before = desk.c.flyout.drawing
    desk.c.show_view(view([*limits[:2], limit("seven_day_opus", 41.0)]))
    assert desk.c.flyout.drawing != before
    desk.c.show_view(view(limits[:2]))  # the limit went away
    assert not desk.c.flyout.isVisible()


def test_nothing_is_shown_while_dragging(make):
    desk = make(along=0.5)
    desk.point_at("today")
    strip = desk.c.strip
    start = QPointF(strip.pos() + QPoint(30, 30))
    strip.press(start)
    strip.drag(start + QPointF(0, 80))
    assert not desk.c.flyout.isVisible()
    assert desk.c.toolbar.windowOpacity() == 0  # still there, as it has the mouse when its grip is dragged
    desk.c.show_view(view())
    assert not desk.c.flyout.isVisible()
    strip.release(start + QPointF(0, 80))
    assert desk.open == (False, False)
    assert desk.saved == [desk.c.state]
    assert desk.c.state.along > 0.5
    desk.point_at("today")
    assert desk.c.toolbar.windowOpacity() == 1


def test_strip_is_placed_again_when_displays_change(make):
    desk = make(display="second")
    desk.point_at("today")
    desk.displays = [MAIN]
    desk.c.place_again()
    assert desk.c.strip.geometry().right() == 1599
    assert desk.open == (False, False)
    desk.displays = [MAIN, SECOND]
    desk.c.place_again()
    assert desk.c.strip.geometry().right() == 2799
    assert desk.saved == []


# --- buttons and menu -------------------------------------------------------------------------


def test_buttons(make, qtbot):
    desk = make()
    desk.point_at("today")
    desk.press_button(toolbar.REFRESH, qtbot)
    assert desk.signals == ["refresh"]
    desk.press_button(toolbar.LAYER, qtbot)
    assert desk.saved[-1].layer is Layer.BEHIND
    assert not desk.c.strip.backing.on_top
    assert desk.c.toolbar.isVisible()
    desk.press_button(toolbar.LAYER, qtbot)
    assert desk.saved[-1].layer is Layer.TOP


def choose(desk, qtbot, *path):
    """Open the menu and trigger an item in it, such as Theme, Light."""
    desk.point_at("today")
    desk.press_button(toolbar.MENU, qtbot)
    menu = desk.c.menu
    for text in path[:-1]:
        menu = next(a.menu() for a in menu.actions() if a.text() == text)
    next(a for a in menu.actions() if a.text() == path[-1]).trigger()
    desk.c.hide_extras()


def test_toolbar_stays_while_the_menu_is_open(make, qtbot):
    desk = make()
    desk.point_at("today")
    desk.press_button(toolbar.MENU, qtbot)
    assert desk.c.menu is not None
    assert not desk.c.flyout.isVisible()
    desk.c.toolbar.left.emit()
    desk.leave()
    qtbot.wait(600)
    assert desk.c.toolbar.isVisible()
    desk.c.menu.close()
    assert desk.c.menu is None
    qtbot.waitUntil(lambda: not desk.c.toolbar.isVisible(), timeout=1000)


def test_menu_closes_when_the_user_goes_to_another_app(make, qtbot):
    desk = make()
    desk.point_at("today")
    desk.press_button(toolbar.MENU, qtbot)
    desk.c.menu._app_state_changed(Qt.ApplicationState.ApplicationInactive)
    assert desk.c.menu is None


def test_choices_in_the_menu(make, qtbot):
    desk = make(along=0.25)
    choose(desk, qtbot, "Theme", "Light")
    assert desk.saved[-1].theme is Theme.LIGHT
    assert desk.c.toolbar.theme is desk.c.flyout.theme is desk.c.strip.theme is Theme.LIGHT
    choose(desk, qtbot, "Chart by", "Tokens")
    assert desk.saved[-1].measure is Measure.TOKENS
    choose(desk, qtbot, "Dock to", "Top")
    assert (desk.saved[-1].edge, desk.saved[-1].along) == (Edge.TOP, 0.25)
    assert desk.c.strip.height() == 64
    choose(desk, qtbot, "Open settings file")
    assert desk.signals == ["settings"]
    choose(desk, qtbot, "Hide")
    assert not desk.c.visible
    assert not desk.c.strip.isVisible()
    assert desk.saved[-1] == desk.c.state


@pytest.mark.parametrize("edge", [Edge.LEFT, Edge.RIGHT, Edge.TOP, Edge.BOTTOM])
def test_undocking_leaves_a_gap(make, qtbot, edge):
    desk = make(edge=edge, display="second")
    choose(desk, qtbot, "Dock to", "Float")
    strip, state = desk.c.strip.geometry(), desk.saved[-1]
    assert (state.edge, state.display) == (Edge.FLOAT, "second")
    assert strip.width() == 64
    work = SECOND.work
    gaps = {
        Edge.LEFT: strip.x() - work.x,
        Edge.RIGHT: work.right - strip.x() - strip.width(),
        Edge.TOP: strip.y() - work.y,
        Edge.BOTTOM: work.bottom - strip.y() - strip.height(),
    }
    assert gaps[edge] == 24
    count = len(desk.saved)
    choose(desk, qtbot, "Dock to", "Float")  # it does already
    assert len(desk.saved) == count


def test_menu_has_what_there_is(qtbot):
    def items(menu):
        return {a.text(): a for a in menu.actions() if not a.isSeparator()}

    menu = StripMenu(StripState(edge=Edge.TOP, range_days=90), [Design.SLIVER, Design.WIDE], ranges=True)
    qtbot.addWidget(menu)
    top = items(menu)
    assert list(top) == ["Design", "Theme", "Dock to", "Chart by", "Chart range", "Open settings file", "Hide"]
    assert list(items(top["Design"].menu())) == ["Sliver", "Wide"]
    checked = [a.text() for m in menu.findChildren(QMenu) for a in m.actions() if a.isChecked()]
    assert sorted(checked) == ["90 days", "Dark", "Estimated cost", "Sliver", "Top"]
    assert top["Chart range"].menu().isEnabled()
    fixed = StripMenu(StripState(), [Design.SLIVER], ranges=False)
    qtbot.addWidget(fixed)
    assert not items(fixed)["Chart range"].menu().isEnabled()
    chosen = []
    menu.chosen.connect(lambda *a: chosen.append(a))
    items(top["Chart range"].menu())["7 days"].trigger()
    assert chosen == [("range_days", 7)]


def zone_center(desk, gadget, key):
    strip = desk.c.strip
    place = next(p for p in strip.layout_.places if p.gadget == gadget)
    z = next(z for z in strip._drawings[gadget].zones if z.key == key)
    x, y = place.x + place.inset + z.x + z.width / 2, place.y + place.inset + z.y + z.height / 2
    return QPointF(x * strip.scale, y * strip.scale).toPoint()


@pytest.mark.parametrize("edge", [Edge.RIGHT, Edge.TOP])
def test_switches_in_the_chart(make, qtbot, edge):
    desk = make(design=Design.WIDE, edge=edge)
    strip = desk.c.strip
    desk.hover(zone_center(desk, "days", TODAY.isoformat()))
    assert desk.open == (True, True)
    assert strip.cursor().shape() is Qt.CursorShape.ArrowCursor
    desk.hover(zone_center(desk, "days", "range:7"))
    assert desk.open == (True, False)
    assert strip.cursor().shape() is Qt.CursorShape.PointingHandCursor
    qtbot.mouseClick(strip, LEFT_BUTTON, pos=zone_center(desk, "days", "range:7"))
    assert desk.saved[-1].range_days == 7
    assert desk.open == (True, False)
    qtbot.mouseClick(strip, LEFT_BUTTON, pos=zone_center(desk, "days", "measure:tokens"))
    assert (desk.saved[-1].range_days, desk.saved[-1].measure) == (7, Measure.TOKENS)
    count = len(desk.saved)
    for gadget, key in (("days", "measure:tokens"), ("days", TODAY.isoformat()), ("month", "week")):
        qtbot.mouseClick(strip, LEFT_BUTTON, pos=zone_center(desk, gadget, key))
    assert len(desk.saved) == count
    desk.hover(zone_center(desk, "month", "week"))
    assert desk.open == (True, True)
    assert strip.cursor().shape() is Qt.CursorShape.ArrowCursor


# --- state, errors and full screen ------------------------------------------------------------


def test_design_of_another_version_falls_back(make, monkeypatch):
    monkeypatch.delitem(DESIGNS, Design.WIDE)
    assert make(design=Design.WIDE).c.state.design is Design.SLIVER


def test_appearance(make):
    desk = make()
    desk.c.set_appearance(0.3, False)
    assert (desk.c.strip.opacity, desk.c.toolbar.opacity, desk.c.flyout.opacity) == (0.3, 0.80, 0.86)
    assert not any(w.backing.wanted for w in (desk.c.strip, desk.c.toolbar, desk.c.flyout))
    desk.c.set_appearance(1.0, True)
    assert desk.c.flyout.opacity == 1
    assert desk.saved == []


def dots(desk):
    return sum(isinstance(s, Circle) for d in desk.c.strip._drawings.values() for s in d.shapes)


def test_refresh_error_shows_until_the_next_view(make):
    desk = make()
    assert dots(desk) == 0
    desk.point_at("five_hour")
    before = desk.c.flyout.height()
    desk.c.show_refresh_error("Couldn't refresh")
    assert dots(desk) == 2
    assert desk.c.flyout.height() > before
    desk.c.show_view(view())
    assert dots(desk) == 0


def test_without_any_numbers_the_strip_still_shows(qtbot):
    desk = Desk(StripState())
    desk.c.set_shown(True)
    assert desk.c.strip.width() == 64
    desk.c.show_refresh_error("Couldn't refresh")
    assert dots(desk) == 2
    desk.c.close()


def test_strip_hides_while_an_app_is_full_screen(make):
    desk = make()
    desk.point_at("today")
    desk.full_screen = MOVIE
    desk.c._watch()
    assert not desk.c.strip.isVisible()
    assert not desk.c.visible
    assert desk.open == (False, False)
    desk.full_screen = None
    desk.c._watch()
    assert desk.c.strip.isVisible()


def test_user_can_have_the_strip_despite_a_full_screen_app(make):
    desk = make()
    desk.full_screen = MOVIE
    desk.c._watch()
    desk.c.toggle_shown()
    desk.c._watch()
    assert desk.c.strip.isVisible()
    desk.full_screen = None  # another window in front of it for a moment
    desk.c._watch()
    desk.full_screen = MOVIE
    desk.c._watch()
    assert desk.c.strip.isVisible()
    desk.full_screen, desk.unchanged = None, False  # it ended
    desk.c._watch()
    desk.full_screen = MOVIE
    desk.c._watch()
    assert not desk.c.strip.isVisible()


def test_behind_windows_full_screen_apps_do_not_matter(make):
    desk = make(layer=Layer.BEHIND)
    desk.full_screen = MOVIE
    desk.c._watch()
    assert desk.c.strip.isVisible()


def test_toggling(make):
    desk = make(shown=False)
    assert not desk.c.strip.isVisible()
    desk.c.toggle_shown()
    assert desk.c.strip.isVisible()
    desk.point_at("days", 51, 40)
    assert desk.c._about == ("days", TODAY.isoformat())
    desk.c.toggle_shown()
    assert not desk.c.strip.isVisible()
    assert desk.open == (False, False)
    assert not desk.c._watch_timer.isActive()


def test_reset_in_the_past_is_not_a_number(make):
    desk = make()
    desk.c.show_view(view([limit(state="reset", pct=None, resets_in=timedelta(minutes=-5))]))
    desk.point_at("five_hour")
    assert desk.open == (True, True)


def test_strip_behind_a_window_comes_back_from_the_tray(make):
    desk = make(layer=Layer.BEHIND)
    desk.c.set_on_top(True)
    assert desk.saved[-1].layer is Layer.TOP
    assert desk.c.strip.isVisible()
    desk.c.set_shown(False)
    desk.c.set_on_top(True)
    assert desk.c.strip.isVisible()
