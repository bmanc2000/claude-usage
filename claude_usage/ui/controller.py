"""Ties the strip to its toolbar, flyout and menu: what appears when, and what the user's actions change."""

import logging
from dataclasses import replace
from datetime import UTC, datetime
from typing import TYPE_CHECKING

from PySide6.QtCore import QObject, QPoint, Qt, QTimer, Signal
from PySide6.QtGui import QGuiApplication

from claude_usage import placement
from claude_usage.details import gadget_details
from claude_usage.placement import Edge, Rect
from claude_usage.ui import theme, toolbar
from claude_usage.ui.designs import DESIGNS, get_design, has_ranges
from claude_usage.ui.displays import current_displays
from claude_usage.ui.flyout import Flyout
from claude_usage.ui.menu import StripMenu
from claude_usage.ui.state import Layer, Measure, StripState
from claude_usage.ui.strip import Strip
from claude_usage.ui.toolbar import Toolbar
from claude_usage.view_model import empty_view
from claude_usage.win32 import zorder

if TYPE_CHECKING:
    from collections.abc import Callable

    from PySide6.QtWidgets import QWidget

    from claude_usage.placement import Display
    from claude_usage.view_model import WidgetView
    from claude_usage.win32.zorder import FullScreen

# How long they stay after the pointer has left, so that it can be moved onto them.
FLYOUT_LINGER_MS = 260
TOOLBAR_LINGER_MS = 420
_WATCH_MS = 1000  # how often to look for full-screen apps, and to renew the blur

# Zones of a drawing that change a setting when clicked have such a key and the new value, as in "range:7".
_SWITCHES = {"measure": ("measure", Measure), "range": ("range_days", int)}

log = logging.getLogger(__name__)


class StripController(QObject):
    refresh_requested = Signal()
    settings_requested = Signal()

    def __init__(
        self,
        state: StripState,
        save: Callable[[StripState], object],
        displays: Callable[[], tuple[Display, ...]] = current_displays,
        full_screen_beside: Callable[[int], FullScreen | None] = zorder.full_screen_beside,
        unchanged: Callable[[FullScreen], bool] = zorder.unchanged,
        parent: QObject | None = None,
    ) -> None:
        """``save`` is called with the new state whenever the user changed something."""
        super().__init__(parent)
        self._save = save
        self._full_screen_beside, self._unchanged = full_screen_beside, unchanged
        self._view: WidgetView | None = None
        self._about: tuple[str, str] | None = None  # the gadget and zone the flyout is about
        self._blur = True
        self._shown = False  # as far as the user is concerned
        self._covered = False  # hidden by a full-screen app on the strip's display
        self._found: FullScreen | None = None  # the full-screen window last found
        self._overruled: FullScreen | None = None  # one the user asked to have the strip shown despite
        self._menu: StripMenu | None = None
        self.strip = Strip(displays)
        self.toolbar = Toolbar()
        self.flyout = Flyout()
        self._flyout_timer = self._timer(FLYOUT_LINGER_MS, self.hide_flyout)
        self._toolbar_timer = self._timer(TOOLBAR_LINGER_MS, self.toolbar.hide)
        self._watch_timer = self._timer(_WATCH_MS, self._watch, repeat=True)

        self.strip.pointed_at.connect(self._pointed_at)
        self.strip.left.connect(self._left)
        self.strip.clicked.connect(self._clicked)
        self.strip.drag_started.connect(self._drag_started)
        self.strip.dropped.connect(self._change)
        self.strip.drag_cancelled.connect(self.hide_extras)
        self.toolbar.entered.connect(self._toolbar_timer.stop)
        self.toolbar.left.connect(self._left)
        self.toolbar.clicked.connect(self._button_clicked)
        self.toolbar.grip_pressed.connect(self.strip.press)
        self.toolbar.grip_moved.connect(self.strip.drag)
        self.toolbar.grip_released.connect(self._grip_released)
        self.toolbar.grip_lost.connect(self.strip.mouse_lost)
        self.flyout.entered.connect(self._flyout_timer.stop)
        self.flyout.left.connect(self._left)

        if state.design not in DESIGNS:  # saved by another version
            state = replace(state, design=StripState().design)
        self._apply(state)

    def _timer(self, delay: int, action: Callable[[], None], repeat: bool = False) -> QTimer:
        timer = QTimer(self)
        timer.setSingleShot(not repeat)
        timer.setInterval(delay)
        timer.timeout.connect(action)
        return timer

    # --- from the app -------------------------------------------------------------------------

    @property
    def state(self) -> StripState:
        return self.strip.state

    @property
    def visible(self) -> bool:
        """Whether the strip is there for the user to see, so that the tray icon hides it rather than shows it."""
        return self._shown and not self._covered

    @property
    def menu(self) -> StripMenu | None:
        """The menu while it is open."""
        return self._menu if self._menu is not None and self._menu.isVisible() else None

    def watch_displays(self) -> None:
        """Place the strip again whenever displays come, go or change."""
        app = QGuiApplication.instance()
        app.screenAdded.connect(self._watch_screen)
        app.screenRemoved.connect(self._displays_changed)
        app.primaryScreenChanged.connect(self._displays_changed)
        for screen in app.screens():
            self._watch_screen(screen)

    def _watch_screen(self, screen) -> None:
        screen.geometryChanged.connect(self._displays_changed)
        screen.availableGeometryChanged.connect(self._displays_changed)
        screen.logicalDotsPerInchChanged.connect(self._displays_changed)
        self._displays_changed()

    def _displays_changed(self, *_) -> None:
        # Not at once: Windows reports one change in several steps, and Qt's list of displays is updated in between.
        QTimer.singleShot(0, self, self.place_again)

    def place_again(self) -> None:
        before = self.strip.geometry()
        self.strip.refit()
        if self.strip.geometry() != before:
            self.hide_extras()  # they are beside the old place

    def set_appearance(self, opacity: float, blur: bool) -> None:
        """Strength of the strip's glass, from 0 to 1, and whether what is behind is blurred."""
        self._blur = blur
        self.strip.set_glass(opacity, blur)
        self._dress_extras()

    def show_view(self, view: WidgetView) -> None:
        self._view = view
        self.strip.show_view(view)
        if self._about is not None and self.flyout.isVisible():
            self.show_flyout(*self._about)

    def show_refresh_error(self, text: str) -> None:
        """The numbers could not be renewed: say so on the limits, until there is a new view."""
        self.show_view(replace(self._view or empty_view(datetime.now(UTC)), refresh_error=text))

    def set_shown(self, shown: bool) -> None:
        """Show or hide the strip, as the user asks."""
        if shown and self._shown and self._covered:  # hidden by us, not by the user, who wants it back
            self._overruled, self._covered = self._found, False
        self._shown = shown
        self._update()

    def set_on_top(self, on_top: bool) -> None:
        self._change(replace(self.state, layer=Layer.TOP if on_top else Layer.BEHIND))
        if on_top:
            self.set_shown(True)

    def toggle_shown(self) -> None:
        self.set_shown(not self.visible)

    def _update(self) -> None:
        if self._shown:
            self._watch_timer.start()
        else:
            self._watch_timer.stop()
        if self.visible == self.strip.isVisible():
            return
        if self.visible:
            if self._view is None:
                self.show_view(empty_view(datetime.now(UTC)))
            self.strip.refit()
            self.strip.show()
        else:
            self.hide_extras()
            self.strip.hide()

    def _watch(self) -> None:
        for window in (self.strip, self.toolbar, self.flyout):
            window.backing.refresh()
        self._look_for_full_screen()

    def _look_for_full_screen(self) -> None:
        on_top = self.state.layer is Layer.TOP  # behind windows it is not in the way
        found = self._full_screen_beside(self.strip.backing.handle()) if on_top else None
        if self._overruled:
            if found == self._overruled:
                found = None
            elif found or not self._unchanged(self._overruled):
                self._overruled = None
        self._found = found
        if bool(found) == self._covered:
            return
        self._covered = bool(found)
        if found:
            log.info("Hidden while an app is full screen (%s)", found)
        else:
            log.info("Back after an app was full screen")
        self._update()

    def close(self) -> None:
        self._watch_timer.stop()
        self.hide_extras()
        for window in (self.strip.guide, self.toolbar, self.flyout, self.strip):
            window.close()

    # --- toolbar and flyout -------------------------------------------------------------------

    def _pointed_at(self, gadget: str | None, zone: str) -> None:
        self._toolbar_timer.stop()
        if _switch(zone):
            self.strip.setCursor(Qt.CursorShape.PointingHandCursor)
        else:
            self.strip.unsetCursor()
        if not self.toolbar.isVisible():
            self.show_toolbar()
        if gadget is None:  # between two gadgets: leave the flyout as it is
            return
        self._flyout_timer.stop()
        if (gadget, zone) != self._about:
            self.show_flyout(gadget, zone)

    def show_toolbar(self) -> None:
        if display := self.strip.display():
            self.toolbar.set_vertical(self.strip.vertical)
            _move(self.toolbar, self._toolbar_rect(display))
            self.toolbar.conceal(False)
            self.toolbar.show()

    def _toolbar_rect(self, display: Display) -> Rect:
        size = self.toolbar.size()
        return placement.place_toolbar(
            _rect(self.strip), size.width(), size.height(), display.work, self.strip.vertical
        )

    def show_flyout(self, gadget: str, zone: str = "") -> None:
        """Open the flyout, or change what it says without closing it if it is about the same gadget."""
        display, place = self.strip.display(), self.strip.gadget_rect(gadget)
        details = None
        if self._view is not None:
            days = get_design(self.state.design).chart_days(self.state)
            details = gadget_details(gadget, zone, self._view, days)
        if self._about is None or self._about[0] != gadget:
            self.hide_flyout()
        if details is None or display is None or place is None:
            self.hide_flyout()
            return
        self._about = gadget, zone
        self.flyout.show_details(details)
        place.translate(self.strip.pos())
        anchor = Rect(place.x(), place.y(), place.width(), place.height())
        size = self.flyout.size()
        bar = self._toolbar_rect(display)
        _move(
            self.flyout,
            placement.place_flyout(anchor, size.width(), size.height(), bar, display.work, self.strip.vertical),
        )
        self.flyout.show()

    def hide_flyout(self) -> None:
        self._flyout_timer.stop()
        self._about = None
        self.flyout.hide()

    def hide_extras(self) -> None:
        if self._menu is not None:
            self._menu.close()
        self._toolbar_timer.stop()
        self.toolbar.hide()
        self.hide_flyout()

    def _left(self) -> None:
        self._flyout_timer.start()
        if self.menu is None:
            self._toolbar_timer.start()

    # --- actions ------------------------------------------------------------------------------

    def _drag_started(self) -> None:
        self.hide_flyout()
        self.strip.unsetCursor()
        self._toolbar_timer.stop()
        # When the grip is dragged the toolbar has the mouse, and would lose it if it were hidden.
        self.toolbar.conceal(True)

    def _grip_released(self, pointer) -> None:
        self.strip.release(pointer)
        self.toolbar.hide()

    def _change(self, state: StripState) -> None:
        self.hide_extras()
        self._apply(state)
        self._save(state)

    def _apply(self, state: StripState) -> None:
        self.strip.set_state(state)
        self.toolbar.set_layer(state.layer)
        self._dress_extras()

    def _dress_extras(self) -> None:
        """The toolbar and the flyout have texts to read, so their glass is never thinner than the mockup's."""
        for window, least in ((self.toolbar, theme.TOOLBAR_OPACITY), (self.flyout, theme.FLYOUT_OPACITY)):
            window.set_appearance(self.state.theme, max(least, self.strip.opacity), self._blur)

    def _clicked(self, _gadget: str, zone: str) -> None:
        if (switch := _switch(zone)) is None:
            return
        state = replace(self.state, **dict([switch]))
        if state != self.state:
            self._change(state)
            self.show_toolbar()  # the pointer is still on the strip

    def _button_clicked(self, button: str) -> None:
        if button == toolbar.LAYER:
            layer = Layer.BEHIND if self.state.layer is Layer.TOP else Layer.TOP
            self._change(replace(self.state, layer=layer))
            self.show_toolbar()
        elif button == toolbar.REFRESH:
            self.refresh_requested.emit()
        elif button == toolbar.MENU:
            self._open_menu()

    def _open_menu(self) -> None:
        display = self.strip.display()
        if display is None:
            return
        self.hide_flyout()
        self._toolbar_timer.stop()
        if self._menu is not None:
            self._menu.deleteLater()
        menu = self._menu = StripMenu(self.state, DESIGNS, has_ranges(get_design(self.state.design), self.state))
        menu.chosen.connect(self._chosen)
        menu.settings_requested.connect(self.settings_requested)
        menu.hide_requested.connect(lambda: self.set_shown(False))
        menu.aboutToHide.connect(self._menu_closing)
        button = self.toolbar.button_rect(toolbar.MENU).toRect().translated(self.toolbar.pos())
        anchor = Rect(button.x(), button.y(), button.width(), button.height())
        size = menu.sizeHint()
        at = placement.place_flyout(anchor, size.width(), size.height(), anchor, display.work, self.strip.vertical)
        menu.popup(QPoint(at.x, at.y))
        menu.activateWindow()  # so that a click in another app closes it, and the keyboard works in it

    def _menu_closing(self) -> None:
        # The menu still counts as open now. The pointer may be anywhere: if it is on the strip, moving it stops this.
        self._toolbar_timer.start()

    def _chosen(self, field: str, value: object) -> None:
        if field == "edge" and value is Edge.FLOAT:
            if self.state.edge is not Edge.FLOAT:
                self._change(self.strip.undocked())
        else:
            self._change(replace(self.state, **{field: value}))


def _switch(zone: str) -> tuple[str, object] | None:
    """The field of the state that a zone changes, and its new value; None if the zone is not a switch."""
    name, _, value = zone.partition(":")
    if name not in _SWITCHES:
        return None
    field, kind = _SWITCHES[name]
    return field, kind(value)


def _rect(window: QWidget) -> Rect:
    g = window.geometry()
    return Rect(g.x(), g.y(), g.width(), g.height())


def _move(window: QWidget, rect: Rect) -> None:
    window.move(rect.x, rect.y)
