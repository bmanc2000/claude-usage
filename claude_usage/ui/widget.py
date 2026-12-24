"""The widget window: renders a ``WidgetView``; remembers its position, view, pin and range."""

import json
import logging
import math
from datetime import UTC, datetime
from typing import TYPE_CHECKING, override

from PySide6.QtCore import QPoint, QRect, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QGuiApplication, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QSizePolicy,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from claude_usage import winblur
from claude_usage.ui import theme
from claude_usage.ui.chart import TokenChart
from claude_usage.view_model import LimitRow, WidgetView, format_age, format_tokens

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

log = logging.getLogger(__name__)

RANGES = (7, 30, 90)
_DEFAULT_RANGE = 30
_BACKUP_SUFFIX = " · backup unavailable"
_MAX_COORD = 1_000_000  # larger saved coordinates are treated as invalid
_NEAR_SCREEN_PX = 200  # a saved position this close to a screen is pulled onto it


def _style(opacity: float) -> str:
    tile = QColor(theme.PANEL)
    tile_rgba = f"rgba({tile.red()}, {tile.green()}, {tile.blue()}, {_alpha(opacity)})"
    return f"""
QLabel {{ color: {theme.TEXT}; background: transparent; }}
QLabel[role="dim"] {{ color: {theme.DIM}; font-size: 12px; }}
QLabel[role="header"] {{ color: {theme.DIM}; font-size: 12px; }}
QLabel[role="title"] {{ font-size: 13px; font-weight: 600; }}
QLabel[role="pct"] {{ font-weight: 600; }}
QLabel[role="pct-stale"] {{ color: {theme.DIM}; font-weight: 600; }}
QLabel[role="tile-value"] {{ font-size: 18px; font-weight: 600; }}
QFrame#tile {{ background: {tile_rgba}; border-radius: 6px; }}
QFrame#rule {{ background: {theme.LINE}; border: none; }}
QToolButton {{ color: {theme.DIM}; background: transparent; border: none; border-radius: 4px;
    font-size: 12px; padding: 2px 4px; }}
QToolButton:hover {{ color: {theme.TEXT}; background: {theme.LINE}; }}
QToolButton:checked {{ background: {theme.LINE}; }}
QToolButton[role="range"] {{ font-size: 12px; padding: 0px; }}
QToolButton[role="glyph"] {{ font-size: 17px; padding: 0px 4px; }}
QToolButton[role="range"]:checked {{ color: {theme.TEXT}; background: transparent; text-decoration: underline; }}
"""


def _alpha(opacity: float) -> int:
    return round(min(max(opacity, 0.0), 1.0) * 255)


def _label(text: str = "", role: str | None = None) -> QLabel:
    lbl = QLabel(text)
    if role:
        lbl.setProperty("role", role)
    if role == "header":
        font = lbl.font()
        font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 0.9)
        lbl.setFont(font)
    return lbl


def _rule() -> QFrame:
    line = QFrame()
    line.setObjectName("rule")
    line.setFixedHeight(1)
    return line


def short_reset(text: str) -> str:
    """The compact view's sub-line: ``Resets in 2h 14m · 11:32 AM`` → ``resets 2h 14m``."""
    if text.startswith("Resets in "):
        return "resets " + text.removeprefix("Resets in ").split(" · ")[0]
    if text.startswith("Resets "):
        return "resets " + text.removeprefix("Resets ").split(" ")[0]
    return text


def _nearest_area(pos: QPoint) -> QRect | None:
    """Available geometry of the screen containing ``pos``, else of the nearest one within reach."""
    best, best_dist = None, _NEAR_SCREEN_PX + 1
    for screen in QGuiApplication.screens():
        area = screen.availableGeometry()
        dx = max(area.left() - pos.x(), 0, pos.x() - area.right())
        dy = max(area.top() - pos.y(), 0, pos.y() - area.bottom())
        dist = max(dx, dy)
        if dist < best_dist:
            best, best_dist = area, dist
    return best


class LimitBar(QWidget):
    """A rounded 8 px bar filled to ``fraction`` in one of the ok/warn/bad colors."""

    def __init__(self, fraction: float, color: str) -> None:
        super().__init__()
        self._fraction = max(0.0, min(fraction, 1.0))
        self._color = color
        self.setFixedHeight(8)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def fraction(self) -> float:
        return self._fraction

    def fill_color(self) -> str:
        return self._color

    @override
    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(theme.TRACK))
        p.drawRoundedRect(QRectF(self.rect()), 4, 4)
        if self._fraction > 0:
            p.setBrush(QColor(self._color))
            p.drawRoundedRect(QRectF(0, 0, max(self.width() * self._fraction, 8), self.height()), 4, 4)


class _Dot(QWidget):
    def __init__(self) -> None:
        super().__init__()
        self._color = theme.OK
        self.setFixedSize(7, 7)

    def color(self) -> str:
        return self._color

    def set_color(self, color: str) -> None:
        self._color = color
        self.update()

    @override
    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(self._color))
        p.drawEllipse(self.rect())


class _TitleBar(QWidget):
    """Drag to move the window; double-click to switch views."""

    double_clicked = Signal()
    drag_finished = Signal()

    def __init__(self, window: QWidget) -> None:
        super().__init__()
        self._window = window
        self._drag_offset: QPoint | None = None

    @override
    def mousePressEvent(self, e) -> None:
        if e.button() == Qt.MouseButton.LeftButton:
            self._drag_offset = e.globalPosition().toPoint() - self._window.frameGeometry().topLeft()
        super().mousePressEvent(e)

    @override
    def mouseMoveEvent(self, e) -> None:
        if self._drag_offset is not None and e.buttons() & Qt.MouseButton.LeftButton:
            self._window.move(e.globalPosition().toPoint() - self._drag_offset)
        super().mouseMoveEvent(e)

    @override
    def mouseReleaseEvent(self, e) -> None:
        if self._drag_offset is not None and e.button() == Qt.MouseButton.LeftButton:
            self._drag_offset = None
            self.drag_finished.emit()
        super().mouseReleaseEvent(e)

    @override
    def mouseDoubleClickEvent(self, e) -> None:
        if e.button() == Qt.MouseButton.LeftButton:
            self._drag_offset = None
            self.double_clicked.emit()
        super().mouseDoubleClickEvent(e)


class UsageWidget(QWidget):
    """Frameless always-available panel. Pass ``state_file`` to remember position and view between runs."""

    refresh_requested = Signal()
    range_changed = Signal(int)
    settings_requested = Signal()
    hide_requested = Signal()

    def __init__(
        self,
        state_file: Path | None = None,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
        parent: QWidget | None = None,
        blur_setter: Callable[[int, bool], bool] = winblur.set_blur,
    ) -> None:
        super().__init__(parent)
        self._state_file = state_file
        self._clock = clock
        self._view: WidgetView | None = None
        self._compact = False
        self._pinned = False
        self._range_days = _DEFAULT_RANGE
        self._restoring = False
        self._placed = False  # True once a position was restored or dragged; then size changes re-clamp it
        self._row_labels: list[str] = []
        self._refresh_error: str | None = None
        self._opacity = 1.0
        self._blur = False
        self._blur_applied = False  # whether the native window currently has blur on
        self._blur_setter = blur_setter

        self.setWindowTitle("Claude usage")
        self.setWindowFlags(self._flags())
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setFont(theme.base_font())
        self.setStyleSheet(_style(self._opacity))

        root = QVBoxLayout(self)
        root.setContentsMargins(1, 1, 1, 1)  # leaves the 1 px border visible
        root.setSpacing(0)

        self._buttons: dict[str, QToolButton] = {}
        self._title_bar = self._build_title_bar()
        root.addWidget(self._title_bar)
        root.addWidget(_rule())

        self._limits_section = QWidget()
        lim = QVBoxLayout(self._limits_section)
        lim.setSpacing(0)
        self._limits_header = QWidget()
        head = QHBoxLayout(self._limits_header)
        head.setContentsMargins(0, 0, 0, 0)
        head.addWidget(_label("PLAN LIMITS", "header"))
        head.addStretch()
        self._plan_label = _label("", "header")
        head.addWidget(self._plan_label)
        lim.addWidget(self._limits_header)
        self._rows_box = QVBoxLayout()
        self._rows_box.setContentsMargins(0, 0, 0, 0)
        self._rows_box.setSpacing(0)
        lim.addLayout(self._rows_box)
        root.addWidget(self._limits_section)
        root.addWidget(_rule())

        self._tokens_section, self._tile_values = self._build_tokens()
        root.addWidget(self._tokens_section)
        self._tokens_rule = _rule()
        root.addWidget(self._tokens_rule)

        self._chart_section = self._build_chart()
        root.addWidget(self._chart_section)
        self._chart_rule = _rule()
        root.addWidget(self._chart_rule)

        root.addWidget(self._build_footer())

        self._apply_layout()

    # --- construction ---------------------------------------------------------------------------

    def _button(self, key: str, text: str, tip: str, slot: Callable[[], None], checkable: bool = False) -> QToolButton:
        b = QToolButton()
        b.setText(text)
        b.setToolTip(tip)
        b.setCheckable(checkable)
        b.setCursor(Qt.CursorShape.PointingHandCursor)
        b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        b.clicked.connect(slot)
        self._buttons[key] = b
        return b

    def _build_title_bar(self) -> _TitleBar:
        bar = _TitleBar(self)
        bar.double_clicked.connect(lambda: self.set_compact(not self._compact))
        bar.drag_finished.connect(self._drag_finished)
        bar.setToolTip("Drag to move · Double-click to switch between full and compact view")
        lay = QHBoxLayout(bar)
        lay.setContentsMargins(12, 6, 8, 6)
        lay.setSpacing(4)
        self._title = _label("Claude usage", "title")
        lay.addWidget(self._title)
        lay.addStretch()
        lay.addWidget(self._button("compact", "⤡", "Compact view", lambda: self.set_compact(True)))
        lay.addWidget(self._button("pin", "📌", "Keep on top", lambda: self.set_pinned(not self._pinned), True))
        lay.addWidget(self._button("refresh", "⟳", "Refresh now", self.refresh_requested.emit))
        lay.addWidget(self._button("settings", "⚙", "Open settings", self.settings_requested.emit))
        lay.addWidget(self._button("close", "✕", "Hide to tray", self._hide_to_tray))
        lay.addWidget(self._button("expand", "⤢", "Full view", lambda: self.set_compact(False)))
        for key in ("compact", "expand", "refresh"):  # arrow glyphs are tiny at the 12 px button size
            self._buttons[key].setProperty("role", "glyph")
        return bar

    def _build_tokens(self) -> tuple[QWidget, list[QLabel]]:
        section = QWidget()
        lay = QVBoxLayout(section)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(8)
        head = QHBoxLayout()
        head.addWidget(_label("TOKENS", "header"))
        head.addStretch()
        head.addWidget(_label("ALL MODELS", "header"))
        lay.addLayout(head)
        tiles = QHBoxLayout()
        tiles.setSpacing(8)
        values = []
        for caption in ("Today", "7 days", "30 days"):
            tile = QFrame()
            tile.setObjectName("tile")
            tl = QVBoxLayout(tile)
            tl.setContentsMargins(8, 6, 8, 7)
            tl.setSpacing(0)
            value = _label("0", "tile-value")
            tl.addWidget(value)
            tl.addWidget(_label(caption, "dim"))
            tiles.addWidget(tile, 1)
            values.append(value)
        lay.addLayout(tiles)
        return section, values

    def _build_chart(self) -> QWidget:
        section = QWidget()
        lay = QVBoxLayout(section)
        lay.setContentsMargins(14, 12, 14, 10)
        lay.setSpacing(8)
        head = QHBoxLayout()
        head.setSpacing(3)
        self._chart_title = _label("", "header")
        head.addWidget(self._chart_title)
        head.addStretch()
        for i, days in enumerate(RANGES):
            if i:
                head.addWidget(_label("·", "header"))
            b = self._button(
                f"range{days}", f"{days}D", f"Last {days} days", lambda _checked=False, d=days: self.set_range(d), True
            )
            b.setProperty("role", "range")
            head.addWidget(b)
        lay.addLayout(head)
        self._chart = TokenChart()
        lay.addWidget(self._chart)
        return section

    def _build_footer(self) -> QWidget:
        footer = QWidget()
        lay = QHBoxLayout(footer)
        lay.setContentsMargins(14, 8, 14, 9)
        lay.setSpacing(5)
        self._dot = _Dot()
        lay.addWidget(self._dot, 0, Qt.AlignmentFlag.AlignVCenter)
        self._footer_left = _label("", "dim")
        lay.addWidget(self._footer_left)
        lay.addStretch()
        self._footer_right = _label("", "dim")
        lay.addWidget(self._footer_right)
        return footer

    # --- public API -----------------------------------------------------------------------------

    def apply_view(self, v: WidgetView) -> None:
        self._view = v
        self._refresh_error = None
        self._render()

    def show_refresh_error(self, text: str) -> None:
        """Replace the footer's limits text with ``text`` until the next view arrives."""
        self._refresh_error = text
        self._render_footer(self._view)

    def set_compact(self, on: bool) -> None:
        self._compact = on
        self._apply_layout()
        self.save_state()

    def is_compact(self) -> bool:
        return self._compact

    def set_pinned(self, on: bool) -> None:
        self._pinned = on
        self._buttons["pin"].setChecked(on)
        visible = self.isVisible()
        self.setWindowFlags(self._flags())
        if visible:
            self.show()
        self.save_state()

    def is_pinned(self) -> bool:
        return self._pinned

    def set_appearance(self, opacity: float, blur: bool) -> None:
        """Background opacity (text, bars and the chart stay solid) and blur behind the window."""
        self._opacity = opacity
        self._blur = blur
        self.setStyleSheet(_style(opacity))
        self.update()
        self._apply_blur()

    def opacity(self) -> float:
        return self._opacity

    def background_color(self) -> QColor:
        color = QColor(theme.BG)
        color.setAlpha(_alpha(self._opacity))
        return color

    def _apply_blur(self) -> None:
        # Pinning recreates the native window, which loses the blur; showEvent calls this again.
        if not self._blur and not self._blur_applied:
            return
        hwnd = int(self.internalWinId())
        if not hwnd:
            return
        ok = self._blur_setter(hwnd, self._blur)
        self._blur_applied = self._blur and ok

    def set_range(self, days: int) -> None:
        changed = days != self._range_days
        self._range_days = days
        self._sync_range_buttons()
        if changed:
            self.save_state()
            self.range_changed.emit(days)

    def range_days(self) -> int:
        return self._range_days

    def limit_labels(self) -> list[str]:
        return list(self._row_labels)

    def title_bar(self) -> QWidget:
        return self._title_bar

    def button(self, key: str) -> QToolButton:
        return self._buttons[key]

    def texts(self) -> list[str]:
        """Text of every visible-in-layout label, for tests."""
        return [lbl.text() for lbl in self.findChildren(QLabel) if not lbl.isHidden() and self._shown(lbl)]

    def footer_texts(self) -> tuple[str, str]:
        return self._footer_left.text(), self._footer_right.text()

    def footer_tooltip(self) -> str:
        return self._footer_left.toolTip()

    def footer_dot_color(self) -> str:
        return self._dot.color()

    # --- state ----------------------------------------------------------------------------------

    def save_state(self) -> None:
        if self._state_file is None or self._restoring:
            return
        state = {
            "x": self.x(),
            "y": self.y(),
            "compact": self._compact,
            "pinned": self._pinned,
            "range_days": self._range_days,
        }
        try:
            self._state_file.write_text(json.dumps(state), encoding="utf-8")
        except OSError:
            log.exception("Could not save the window state")

    def restore_state(self) -> None:
        """Apply the saved state; anything missing or invalid falls back to the default."""
        state = self._read_state()
        self._restoring = True
        try:
            compact = state.get("compact")
            pinned = state.get("pinned")
            days = state.get("range_days")
            self.set_compact(compact if isinstance(compact, bool) else False)
            self.set_pinned(pinned if isinstance(pinned, bool) else False)
            self._range_days = days if days in RANGES else _DEFAULT_RANGE
            self._sync_range_buttons()
            x, y = state.get("x"), state.get("y")
            valid = all(type(v) is int and abs(v) <= _MAX_COORD for v in (x, y))
            self.move(self._clamp(QPoint(x, y) if valid else None))
            self._placed = True
        finally:
            self._restoring = False

    def _read_state(self) -> dict:
        if self._state_file is None:
            return {}
        try:
            data = json.loads(self._state_file.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return {}
        except OSError, ValueError:
            log.warning("Ignoring an unreadable window state file")
            return {}
        return data if isinstance(data, dict) else {}

    def _clamp(self, pos: QPoint | None) -> QPoint:
        """Move ``pos`` just enough that the whole window is inside the screen containing or nearest it.

        Centers on the primary screen when there is no position or no screen within reach.
        """
        size = self.size()
        area = None if pos is None else _nearest_area(pos)
        if area is None:
            area = QGuiApplication.primaryScreen().availableGeometry()
            return area.center() - QPoint(size.width() // 2, size.height() // 2)
        x = max(area.left(), min(pos.x(), area.right() + 1 - size.width()))
        y = max(area.top(), min(pos.y(), area.bottom() + 1 - size.height()))
        return QPoint(x, y)

    # --- events ---------------------------------------------------------------------------------

    def _drag_finished(self) -> None:
        self._placed = True
        self.save_state()

    def _hide_to_tray(self) -> None:
        self.hide()
        self.hide_requested.emit()

    @override
    def closeEvent(self, e) -> None:
        e.ignore()
        self._hide_to_tray()

    @override
    def showEvent(self, e) -> None:
        super().showEvent(e)
        self._apply_blur()

    @override
    def hideEvent(self, e) -> None:
        self.save_state()
        super().hideEvent(e)

    @override
    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        path = QPainterPath()
        path.addRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), theme.RADIUS, theme.RADIUS)
        p.fillPath(path, self.background_color())
        p.setPen(QPen(QColor(255, 255, 255, 20), 1))
        p.drawPath(path)

    # --- rendering ------------------------------------------------------------------------------

    def _flags(self) -> Qt.WindowType:
        flags = Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint
        if self._pinned:
            flags |= Qt.WindowType.WindowStaysOnTopHint
        return flags

    def _shown(self, w: QWidget) -> bool:
        while w is not None and w is not self:
            if w.isHidden():
                return False
            w = w.parentWidget()
        return True

    def _sync_range_buttons(self) -> None:
        for days in RANGES:
            self._buttons[f"range{days}"].setChecked(days == self._range_days)
        self._chart_title.setText(f"DAILY TOKENS · LAST {self._range_days} DAYS")

    def _apply_layout(self) -> None:
        compact = self._compact
        self._title.setText("Claude" if compact else "Claude usage")
        for key in ("compact", "pin", "refresh", "settings", "close"):
            self._buttons[key].setVisible(not compact)
        self._buttons["expand"].setVisible(compact)
        self._limits_header.setVisible(not compact)
        for w in (self._tokens_section, self._tokens_rule, self._chart_section, self._chart_rule):
            w.setVisible(not compact)
        margins = (12, 10, 12, 10) if compact else (14, 12, 14, 4)
        self._limits_section.layout().setContentsMargins(*margins)
        self._footer_right.setVisible(not compact)
        self._sync_range_buttons()
        self._render()

    def _render(self) -> None:
        v = self._view
        self._render_rows(v.limits if v else [])
        if v is not None:
            self._plan_label.setText(v.plan.upper() if v.plan else "")
            for lbl, n in zip(self._tile_values, (v.tiles.today, v.tiles.week, v.tiles.month), strict=True):
                lbl.setText(format_tokens(n))
            self._chart.set_days(v.days)
        self._render_footer(v)
        self._fit()

    def _render_rows(self, rows: list[LimitRow]) -> None:
        while self._rows_box.count():
            item = self._rows_box.takeAt(0)
            row = item.widget()
            if row is not None:
                row.setParent(None)
                row.deleteLater()
        shown = rows[:2] if self._compact else rows
        self._row_labels = [r.short_label if self._compact else r.label for r in shown]
        for i, (row, label) in enumerate(zip(shown, self._row_labels, strict=True)):
            row_widget = self._row_widget(row, label, first=i == 0)
            self._rows_box.addWidget(row_widget)
            # On a visible window Qt shows a new child only later, and a hidden child adds no height, so
            # _fit would size the window without these rows. Show it now so it counts.
            row_widget.show()

    def _row_widget(self, row: LimitRow, label: str, first: bool) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        top_gap = (0 if first else 8) if self._compact else 8
        lay.setContentsMargins(0, top_gap, 0, 0 if self._compact else 8)
        lay.setSpacing(0)
        head = QHBoxLayout()
        head.addWidget(_label(label))
        head.addStretch()
        if row.used_pct is not None:
            head.addWidget(_label(f"{row.used_pct:.0f}%", "pct-stale" if row.state == "stale" else "pct"))
        lay.addLayout(head)
        lay.addSpacing(4)
        fraction = 0.0 if row.used_pct is None else row.used_pct / 100
        lay.addWidget(LimitBar(fraction, theme.BAR_COLORS[row.color]))
        lay.addSpacing(3)
        sub = short_reset(row.reset_text) if self._compact else row.reset_text
        if sub:
            lay.addWidget(_label(sub, "dim"))
        return w

    def _render_footer(self, v: WidgetView | None) -> None:
        if v is None:
            self._footer_left.setText(self._refresh_error or "")
            self._footer_right.setText("")
            self._dot.set_color(theme.BAD if self._refresh_error else theme.OK)
            return
        # Compact mode shows only the first two rows, so only they decide whether it looks stale.
        stale = any(r.state == "stale" for r in v.limits[:2]) if self._compact else v.stale
        self._dot.set_color(theme.WARN if stale else theme.OK)
        self._footer_right.setText(v.footer_tokens)
        text = self._compact_footer(v) if self._compact else v.footer_limits
        # The warning is appended, never swapped in, so the limits' source and age stay visible.
        self._footer_left.setText(text + _BACKUP_SUFFIX if v.backup_error else text)
        self._footer_left.setToolTip(v.backup_error or "")
        if self._refresh_error:
            self._footer_left.setText(self._refresh_error)
            self._dot.set_color(theme.BAD)

    def _compact_footer(self, v: WidgetView) -> str:
        shown = v.limits[:2]
        captured = [r.captured_at for r in shown if r.state != "empty" and r.captured_at is not None]
        if not captured:
            return "No limit data yet"
        # The oldest shown row, as in the full view's footer.
        age = (self._clock() - min(captured)).total_seconds()
        if any(r.state == "stale" for r in shown):
            return f"stale · {math.floor(age / 60)} min"
        return format_age(age)

    def _fit(self) -> None:
        width = theme.COMPACT_WIDTH if self._compact else theme.FULL_WIDTH
        self.setFixedWidth(width)
        # Style sheet fonts apply on polish, and child size hints are cached: refresh both before measuring.
        children = self.findChildren(QWidget)
        self.ensurePolished()
        for child in children:
            child.ensurePolished()
        for child in reversed(children):
            child.updateGeometry()
        lay = self.layout()
        lay.invalidate()
        old_size = self.size()
        self.setFixedHeight(lay.sizeHint().height())
        if self._placed and self.size() != old_size:
            self.move(self._clamp(self.pos()))
