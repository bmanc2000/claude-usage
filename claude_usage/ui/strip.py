"""The strip itself: one window showing the gadgets, docked to an edge or floating, moved by dragging."""

import math
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, override

from PySide6.QtCore import QEvent, QPointF, QRect, Qt, QTimer, Signal
from PySide6.QtGui import QPainter
from PySide6.QtWidgets import QWidget

from claude_usage import placement
from claude_usage.placement import Edge, Rect
from claude_usage.ui import theme as themes
from claude_usage.ui.designs import get_design
from claude_usage.ui.designs.base import Box, Layout, paint
from claude_usage.ui.displays import current_displays
from claude_usage.ui.glass import GlassWindow
from claude_usage.ui.painting import painting
from claude_usage.ui.state import Layer, StripState
from claude_usage.win32.messages import Event

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

    from PySide6.QtGui import QMouseEvent, QPaintEvent

    from claude_usage.placement import Display
    from claude_usage.ui.designs.base import Design, Drawing
    from claude_usage.ui.state import Design as DesignId
    from claude_usage.view_model import WidgetView

DRAG_THRESHOLD = 5
_OPACITY = 0.62  # of the glass, as in winfo
_SPILL = 2  # lines and round ends reach slightly outside a gadget
_CORRECTIONS = 3
_UNDOCK_GAP = 24


@dataclass(frozen=True, slots=True)
class _Fit:
    """What there is room for along an edge, and how large that is."""

    drawings: dict[str, Drawing]  # also those left out
    layout: Layout
    scale: float
    left_out: tuple[str, ...]
    width: int
    height: int


@dataclass(frozen=True, slots=True)
class _Landing:
    """Where the strip goes if it is dropped now."""

    state: StripState
    display: Display
    rect: Rect


class Strip(GlassWindow):
    pointed_at = Signal(object, str)  # a gadget, or None between gadgets, and the key of a zone in it, or ""
    left = Signal()
    clicked = Signal(object, str)  # the same, always with a gadget
    drag_started = Signal()
    dropped = Signal(object)  # the StripState with the new place, which the strip has taken already
    drag_cancelled = Signal()

    def __init__(
        self,
        displays: Callable[[], tuple[Display, ...]] = current_displays,
        design: Callable[[DesignId], Design] = get_design,
    ) -> None:
        super().__init__("Claude usage")
        self._displays = displays
        self._design = design
        self._state = StripState()
        self.opacity = _OPACITY
        self._view: WidgetView | None = None
        # These three are one picture of the strip: every place has a drawing. Only ``refit`` replaces them.
        self._drawings: dict[str, Drawing] = {}
        self.layout_ = Layout(1, 1, (), ())
        self._upright = True
        self._placed: QRect | None = None
        self._corrections = 0
        self.scale = 1.0
        self.left_out: tuple[str, ...] = ()  # gadgets there is no room for
        self._under_pointer: tuple[str | None, str] = (None, "")  # a gadget and the key of a zone in it
        self.guide = _Guide()
        self._pressed_at: QPointF | None = None
        self._grab = QPointF()  # pointer position within the strip when the drag began
        self._dragging = False
        self._second_click = False
        self._snapped: tuple[Display, Edge] | None = None  # the edge it would dock to, during a drag
        self._drag_fits: dict[tuple[str, Rect, Edge], _Fit] = {}

    # --- content ------------------------------------------------------------------------------

    @property
    def state(self) -> StripState:
        return self._state

    @property
    def vertical(self) -> bool:
        """Whether it is laid out upright now. While dragging, that is still the way it was before."""
        return self._upright

    @property
    def dragging(self) -> bool:
        return self._dragging

    def set_state(self, state: StripState) -> None:
        self._state = state
        self._drag_fits.clear()
        self.set_appearance(state.theme, self.opacity, self.backing.wanted, state.layer is Layer.TOP)
        self.refit()

    def set_glass(self, opacity: float, blurred: bool) -> None:
        """Strength of the tint, from 0 to 1, and whether what is behind is blurred."""
        self.set_appearance(self.theme, opacity, blurred, self.backing.on_top)

    def show_view(self, view: WidgetView) -> None:
        """Repaint only what looks different from before."""
        self._view = view
        self._drag_fits.clear()
        drawings = self._draw(self._state, self._upright)
        if not self._dragging and _sizes(drawings) != _sizes(self._drawings):
            self.refit()
            return
        for gadget, before in self._drawings.items():
            drawing = drawings.get(gadget)
            # While dragging the layout stays as it is, so gadgets that came, went or changed size wait for the drop.
            if drawing is None or drawing == before or (drawing.width, drawing.height) != (before.width, before.height):
                continue
            self._drawings[gadget] = drawing
            self._repaint(gadget)

    def _draw(self, state: StripState, vertical: bool) -> dict[str, Drawing]:
        design = self._design(state.design)
        drawings = ((g, design.draw(g, vertical, self._view, state)) for g in design.gadgets(self._view, state))
        return {g: d for g, d in drawings if d is not None}

    def _repaint(self, gadget: str) -> None:
        if (rect := self.gadget_rect(gadget)) is not None:
            self.update(rect.adjusted(-_SPILL, -_SPILL, _SPILL, _SPILL))

    def _point_at(self, position: QPointF | None) -> None:
        """Mark the zone under the pointer."""
        before = self._under_pointer
        self._under_pointer = (None, "") if position is None else self.zone_at(position)
        if self._under_pointer != before:
            for gadget in {before[0], self._under_pointer[0]} - {None}:
                self._repaint(gadget)

    # --- place --------------------------------------------------------------------------------

    def refit(self) -> None:
        """Work out size, scale and place again. Needed when content, settings or displays change."""
        displays = self._displays()
        if self._view is None or self._dragging or not displays:
            return
        state = self._state
        display = placement.find_display(displays, state.display)
        fit = self._fit(state, display.work)
        self._drawings, self.layout_, self.scale, self.left_out = fit.drawings, fit.layout, fit.scale, fit.left_out
        self._upright = placement.is_vertical(state.edge)
        if state.edge is Edge.FLOAT:
            # A remembered position means nothing on another display.
            known = not state.display or placement.match_display((display,), state.display) is not None
            x, y = (state.x, state.y) if known else (display.work.width - fit.width - 24, 24)
            rect = placement.float_at(display, x, y, fit.width, fit.height)
        else:
            rect = placement.dock(display.work, state.edge, fit.width, fit.height, state.along)
        self._placed = QRect(rect.x, rect.y, rect.width, rect.height)
        self.setGeometry(self._placed)
        self.set_panes(self.layout_.panes, self.scale)
        self.update()

    def _fit(self, state: StripState, work: Rect) -> _Fit:
        """The strip as it would be with this state in this work area."""
        design, vertical = self._design(state.design), placement.is_vertical(state.edge)
        drawings = self._draw(state, vertical)
        items = list(drawings.items())

        def length(count: int) -> float:
            layout = design.arrange(items[:count], vertical)
            return layout.height if vertical else layout.width

        count, scale = placement.fit(length, len(items), work.height if vertical else work.width)
        layout = design.arrange(items[:count], vertical)
        width, height = (math.ceil(round(v * scale, 3)) for v in (layout.width, layout.height))
        return _Fit(drawings, layout, scale, tuple(g for g, _ in items[count:]), width, height)

    def undocked(self) -> StripState:
        """Floating where it is now, a little away from its edge."""
        display = self.display()
        if display is None:
            return replace(self._state, edge=Edge.FLOAT)
        state = replace(self._state, display=display.identity, edge=Edge.FLOAT)
        fit = self._fit(state, display.work)
        free = Rect(self.x(), self.y(), fit.width, fit.height)
        rect = placement.keep_inside(free, display.work, _UNDOCK_GAP)
        return replace(state, x=rect.x - display.area.x, y=rect.y - display.area.y)

    def _check_place(self) -> None:
        """Put the strip back if Windows moved or resized it, as it does when the scaling under it changes."""
        if self._placed is None or self._dragging:
            return
        if self.geometry() == self._placed:
            self._corrections = 0
        elif self._corrections < _CORRECTIONS:  # a display smaller than Windows lets a window be must not cause a loop
            self._corrections += 1
            QTimer.singleShot(0, self, self.refit)

    def display(self) -> Display | None:
        """The display the strip is on now."""
        displays = self._displays()
        middle = self.geometry().center()
        return placement.display_at(displays, middle.x(), middle.y()) if displays else None

    def gadget_rect(self, gadget: str) -> QRect | None:
        """Within the window; ``None`` if the gadget is not shown."""
        place = next((p for p in self.layout_.places if p.gadget == gadget), None)
        if place is None:
            return None
        left, top = math.floor(place.x * self.scale), math.floor(place.y * self.scale)
        right = math.ceil((place.x + place.width) * self.scale)
        bottom = math.ceil((place.y + place.height) * self.scale)
        return QRect(left, top, right - left, bottom - top)

    def zone_at(self, position: QPointF) -> tuple[str | None, str]:
        """The gadget at a point in the window, and the key of the zone there. ``None`` and "" where there is none."""
        x, y = position.x() / self.scale, position.y() / self.scale
        for p in self.layout_.places:
            if p.x <= x < p.x + p.width and p.y <= y < p.y + p.height:
                x, y = x - p.x - p.inset, y - p.y - p.inset
                return p.gadget, next((z.key for z in self._drawings[p.gadget].zones if z.contains(x, y)), "")
        return None, ""

    # --- dragging -----------------------------------------------------------------------------
    # Also called by the toolbar's grip, which has the mouse while it is dragged.

    def press(self, pointer: QPointF) -> None:
        self._pressed_at = pointer
        self._grab = pointer - QPointF(self.pos())

    def drag(self, pointer: QPointF) -> None:
        if self._pressed_at is None:
            return
        displays = self._displays()
        if not self._dragging:
            moved = pointer - self._pressed_at
            if math.hypot(moved.x(), moved.y()) < DRAG_THRESHOLD:
                return
            self._dragging = True
            self._drag_fits.clear()
            self._snapped = None
            if displays and self._state.edge is not Edge.FLOAT:
                self._snapped = placement.find_display(displays, self._state.display), self._state.edge
            self._point_at(None)
            self.drag_started.emit()
        landing = self._landing(pointer, displays) if displays else None
        if landing is None or landing.state.edge is Edge.FLOAT:
            self.drag_to(pointer, self._grab)
            self.guide.mark(None, self)
            return
        if placement.is_vertical(landing.state.edge) is self._upright:
            self._slide(landing)
        else:
            self.drag_to(pointer, self._grab)
        self.guide.mark(placement.highlight(landing.rect, landing.state.edge), self)

    def _landing(self, pointer: QPointF, displays: Sequence[Display]) -> _Landing:
        corner = (pointer - self._grab).toPoint()
        free = Rect(corner.x(), corner.y(), self.width(), self.height())
        display, edge = placement.snap(displays, pointer.x(), pointer.y(), free, self._snapped)
        self._snapped = None if edge is None else (display, edge)
        state = replace(self._state, display=display.identity, edge=edge or Edge.FLOAT)
        key = display.identity, display.work, state.edge
        if (fit := self._drag_fits.get(key)) is None:
            fit = self._drag_fits[key] = self._fit(state, display.work)
        # The same part of the strip stays under the pointer, also if it turns or is shown at another scale.
        across, down = self._grab.x() / self.width(), self._grab.y() / self.height()
        if placement.is_vertical(state.edge) is not self._upright:
            across, down = down, across
        x, y = round(pointer.x() - across * fit.width), round(pointer.y() - down * fit.height)
        if edge is None:
            rect = placement.float_at(display, x - display.area.x, y - display.area.y, fit.width, fit.height)
            return _Landing(replace(state, x=rect.x - display.area.x, y=rect.y - display.area.y), display, rect)
        along = placement.along_of(display.work, edge, Rect(x, y, fit.width, fit.height))
        rect = placement.dock(display.work, edge, fit.width, fit.height, along)
        return _Landing(replace(state, along=along), display, rect)

    def _slide(self, landing: _Landing) -> None:
        """Move the window along the edge it would dock to."""
        work, edge, along = landing.display.work, landing.state.edge, landing.state.along
        # The point at ``along`` of the strip lies at ``along`` of the edge, whatever the strip's size on this display.
        if placement.is_vertical(edge):
            side = edge is Edge.RIGHT
            point = QPointF(work.right if side else work.x, work.y + along * work.height)
            grab = QPointF(self.width() if side else 0, along * self.height())
        else:
            side = edge is Edge.BOTTOM
            point = QPointF(work.x + along * work.width, work.bottom if side else work.y)
            grab = QPointF(along * self.width(), self.height() if side else 0)
        self.drag_to(point, grab, landing.display)

    def release(self, pointer: QPointF) -> None:
        """Dock where the guide is, or float where the strip was dropped."""
        displays = self._displays()
        landing = self._landing(pointer, displays) if self._dragging and displays else None
        self._end_drag()
        if landing is not None:
            self.set_state(landing.state)
            self.dropped.emit(landing.state)

    def cancel_drag(self) -> None:
        """The button was released where this window could not see it, such as on the lock screen: go back."""
        dragged = self._dragging
        self._end_drag()
        if dragged:
            self.refit()
            self.drag_cancelled.emit()

    def _end_drag(self) -> None:
        self._dragging, self._pressed_at, self._snapped = False, None, None
        self._drag_fits.clear()
        self.guide.hide()

    @override
    def mouse_lost(self) -> None:
        if self._pressed_at is not None:
            self.cancel_drag()

    @override
    def noticed(self, event: Event) -> None:
        if event is Event.LOCKED:
            self.mouse_lost()

    # --- events -------------------------------------------------------------------------------

    @override
    def paintEvent(self, e: QPaintEvent) -> None:
        with painting(self) as p:
            p.scale(self.scale, self.scale)
            self.paint_glass(p)
            for place in self.layout_.places:
                rect = self.gadget_rect(place.gadget).adjusted(-_SPILL, -_SPILL, _SPILL, _SPILL)
                if e.region().intersects(rect):
                    drawing = self._drawings[place.gadget]
                    marked = (
                        Box(z.x, z.y, z.width, z.height, "track")
                        for z in drawing.zones
                        if self._under_pointer == (place.gadget, z.key)
                    )
                    p.save()
                    p.translate(place.x + place.inset, place.y + place.inset)
                    paint(p, (*marked, *drawing.shapes), self.theme)
                    p.restore()

    @override
    def event(self, e: QEvent) -> bool:
        handled = super().event(e)
        if e.type() in _MOVED:
            self._check_place()
        elif e.type() in _WINDOW_CHANGED and self._placed is not None:
            QTimer.singleShot(0, self, self.refit)
        return handled

    @override
    def mousePressEvent(self, e: QMouseEvent) -> None:
        if e.button() == Qt.MouseButton.LeftButton:
            self._second_click = False
            self.press(e.globalPosition())

    @override
    def mouseDoubleClickEvent(self, e: QMouseEvent) -> None:
        self.mousePressEvent(e)
        self._second_click = True

    @override
    def mouseMoveEvent(self, e: QMouseEvent) -> None:
        if e.buttons() & Qt.MouseButton.LeftButton:
            self.drag(e.globalPosition())
            return
        if self._pressed_at is not None:
            self.cancel_drag()
        self._point_at(e.position())
        self.pointed_at.emit(*self.zone_at(e.position()))

    @override
    def mouseReleaseEvent(self, e: QMouseEvent) -> None:
        if e.button() != Qt.MouseButton.LeftButton or self._pressed_at is None:
            return
        dragged = self._dragging
        self.release(e.globalPosition())
        gadget, key = self.zone_at(e.position())
        if not dragged and not self._second_click and gadget is not None:
            self.clicked.emit(gadget, key)

    @override
    def hideEvent(self, e) -> None:
        self._end_drag()
        self._point_at(None)
        super().hideEvent(e)

    @override
    def closeEvent(self, e) -> None:
        self.guide.close()
        super().closeEvent(e)

    @override
    def leaveEvent(self, _event: QEvent) -> None:
        self._point_at(None)
        self.left.emit()


class _Guide(QWidget):
    """The bar that lights up where the strip would dock."""

    def __init__(self) -> None:
        super().__init__()
        self.setWindowFlags(
            Qt.WindowType.Tool
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.NoDropShadowWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.WindowTransparentForInput
            | Qt.WindowType.WindowDoesNotAcceptFocus
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self._theme = StripState().theme

    def mark(self, rect: Rect | None, strip: Strip) -> None:
        self._theme = strip.theme
        self.setVisible(rect is not None)
        if rect is not None:
            self.setGeometry(rect.x, rect.y, rect.width, rect.height)

    @override
    def paintEvent(self, _event) -> None:
        with painting(self) as p:
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(themes.color(self._theme, "mark"))
            p.drawRoundedRect(self.rect(), 3, 3)


_MOVED = {QEvent.Type.Move, QEvent.Type.Resize}
_WINDOW_CHANGED = {QEvent.Type.DevicePixelRatioChange, QEvent.Type.WinIdChange}


def _sizes(drawings: dict[str, Drawing]) -> list[tuple[str, float, float]]:
    return [(g, d.width, d.height) for g, d in drawings.items()]
