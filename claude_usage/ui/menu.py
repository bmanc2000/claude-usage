"""The menu behind the toolbar's last button: everything about the strip that can be chosen."""

from typing import TYPE_CHECKING

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QActionGroup, QGuiApplication
from PySide6.QtWidgets import QMenu

from claude_usage.placement import Edge
from claude_usage.ui import theme as themes
from claude_usage.ui.state import RANGES, Design, Measure, StripState, Theme

if TYPE_CHECKING:
    from collections.abc import Collection, Mapping

    from PySide6.QtGui import QAction, QColor

_DESIGN_NAMES = {Design.SLIVER: "Sliver", Design.PANELS: "Panels", Design.DIALS: "Dials", Design.WIDE: "Wide"}
_THEME_NAMES = {Theme.DARK: "Dark", Theme.LIGHT: "Light"}
_EDGE_NAMES = {
    Edge.LEFT: "Left",
    Edge.RIGHT: "Right",
    Edge.TOP: "Top",
    Edge.BOTTOM: "Bottom",
    Edge.FLOAT: "Float",
}
_MEASURE_NAMES = {Measure.COST: "Estimated cost", Measure.TOKENS: "Tokens"}
_RANGE_NAMES = {days: f"{days} days" for days in RANGES}


class StripMenu(QMenu):
    """Made anew each time it is opened."""

    chosen = Signal(str, object)  # a field of ``StripState`` and its new value
    settings_requested = Signal()
    hide_requested = Signal()

    def __init__(self, state: StripState, designs: Collection[Design], ranges: bool) -> None:
        """``designs`` are those there are; ``ranges`` says whether the current one lets the chart's range be chosen."""
        super().__init__()
        self._style = _style(state.theme)
        self._dress(self)
        self._choices("Design", "design", {d: n for d, n in _DESIGN_NAMES.items() if d in designs}, state.design)
        self._choices("Theme", "theme", _THEME_NAMES, state.theme)
        self._choices("Dock to", "edge", _EDGE_NAMES, state.edge)
        self.addSeparator()
        self._choices("Chart by", "measure", _MEASURE_NAMES, state.measure)
        self._choices("Chart range", "range_days", _RANGE_NAMES, state.range_days).setEnabled(ranges)
        self.addSeparator()
        self.addAction("Open settings file").triggered.connect(self.settings_requested)
        self.addAction("Hide").triggered.connect(self.hide_requested)
        # A menu opened from a window that never has the focus is not told about clicks in other apps.
        QGuiApplication.instance().applicationStateChanged.connect(self._app_state_changed)

    def _choices(self, title: str, field: str, names: Mapping, current: object) -> QMenu:
        menu = QMenu(title, self)
        self._dress(menu)
        group = QActionGroup(menu)
        for value, name in names.items():
            action: QAction = menu.addAction(name)
            action.setCheckable(True)
            action.setChecked(value == current)
            group.addAction(action)
            action.triggered.connect(lambda _on, f=field, v=value: self.chosen.emit(f, v))
        self.addMenu(menu)
        return menu

    def _dress(self, menu: QMenu) -> None:
        menu.setWindowFlags(
            menu.windowFlags() | Qt.WindowType.FramelessWindowHint | Qt.WindowType.NoDropShadowWindowHint
        )
        menu.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)  # for the round corners
        menu.setStyleSheet(self._style)
        menu.setFont(themes.font(13))

    def _app_state_changed(self, state: Qt.ApplicationState) -> None:
        if state != Qt.ApplicationState.ApplicationActive:
            self.close()


def _style(theme: Theme) -> str:
    def css(color: QColor) -> str:
        return f"rgba({color.red()}, {color.green()}, {color.blue()}, {color.alpha()})"

    ink, dim, track = (css(themes.color(theme, name)) for name in ("ink", "dim", "track"))
    background = themes.color(theme, "tint").name()
    return f"""
        QMenu {{ background: {background}; color: {ink}; border: 1px solid {track}; border-radius: 8px; padding: 4px; }}
        QMenu::item {{ padding: 5px 26px 5px 24px; border-radius: 5px; }}
        QMenu::item:selected {{ background: {track}; }}
        QMenu::item:disabled {{ color: {dim}; }}
        QMenu::separator {{ height: 1px; background: {track}; margin: 4px 8px; }}
        QMenu::indicator {{ width: 6px; height: 6px; border-radius: 3px; margin-left: 9px; }}
        QMenu::indicator:checked {{ background: {ink}; }}
    """
