"""The tray icon and its menu: Show, Refresh, Start at login, Quit."""

from typing import TYPE_CHECKING

from PySide6.QtCore import QObject, QRectF, Qt, Signal
from PySide6.QtGui import QAction, QColor, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import QMenu, QSystemTrayIcon

if TYPE_CHECKING:
    from collections.abc import Callable


# Of the icon alone; the strip has the colors of its theme.
_BACKGROUND, _TRACK, _GREEN, _WHITE = "#1b1b1f", "#2e2e35", "#5fb98b", "#ececf1"


def make_icon() -> QIcon:
    """A dark rounded square with a green usage bar; drawn here so no image assets are needed."""
    icon = QIcon()
    for size in (16, 24, 32, 48, 64):
        pix = QPixmap(size, size)
        pix.fill(Qt.GlobalColor.transparent)
        p = QPainter(pix)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(_BACKGROUND))
        p.drawRoundedRect(QRectF(0, 0, size, size), size * 0.22, size * 0.22)
        pad, h = size * 0.18, size * 0.2
        p.setBrush(QColor(_TRACK))
        p.drawRoundedRect(QRectF(pad, size - pad - h, size - 2 * pad, h), h / 2, h / 2)
        p.setBrush(QColor(_GREEN))
        p.drawRoundedRect(QRectF(pad, size - pad - h, (size - 2 * pad) * 0.6, h), h / 2, h / 2)
        p.setBrush(QColor(_WHITE))
        p.drawRoundedRect(QRectF(pad, pad, (size - 2 * pad) * 0.8, h), h / 2, h / 2)
        p.end()
        icon.addPixmap(pix)
    return icon


class UsageTray(QSystemTrayIcon):
    """Left-click shows or hides the widget; the menu reports what the user picked through signals."""

    show_requested = Signal()
    refresh_requested = Signal()
    quit_requested = Signal()
    toggle_requested = Signal()
    autostart_toggled = Signal(bool)
    on_top_toggled = Signal(bool)

    def __init__(
        self, autostart_enabled: Callable[[], bool], on_top: Callable[[], bool], parent: QObject | None = None
    ) -> None:
        super().__init__(make_icon(), parent)
        self._autostart_enabled, self._on_top = autostart_enabled, on_top
        self.setToolTip("Claude usage")
        # Not parented to the tray (a QObject, not a QWidget); kept alive by this reference.
        self._menu = QMenu()
        self._actions: dict[str, QAction] = {}
        self._add("Show", self.show_requested.emit)
        # The way back for a strip behind a maximized window, where its own menu can't be reached.
        top = self._add("On top of windows", None)
        top.setCheckable(True)
        top.triggered.connect(lambda checked: self.on_top_toggled.emit(checked))
        self._add("Refresh", self.refresh_requested.emit)
        login = self._add("Start at login", None)
        login.setCheckable(True)
        login.toggled.connect(self.autostart_toggled.emit)
        self._menu.addSeparator()
        self._add("Quit", self.quit_requested.emit)
        self._menu.aboutToShow.connect(self.sync_autostart)
        self._menu.aboutToShow.connect(self.sync_on_top)
        self.setContextMenu(self._menu)
        self.activated.connect(self._on_activated)
        self.sync_autostart()
        self.sync_on_top()

    def _add(self, text: str, slot: Callable[[], None] | None) -> QAction:
        action = self._menu.addAction(text)
        if slot is not None:
            action.triggered.connect(slot)
        self._actions[text] = action
        return action

    def action(self, text: str) -> QAction:
        return self._actions[text]

    def sync_autostart(self) -> None:
        """Make the Start at login check mark match the Startup folder, without emitting a toggle."""
        login = self._actions["Start at login"]
        login.blockSignals(True)
        try:
            login.setChecked(self._autostart_enabled())
        finally:
            login.blockSignals(False)

    def sync_on_top(self) -> None:
        self._actions["On top of windows"].setChecked(self._on_top())

    def _on_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason == QSystemTrayIcon.ActivationReason.Trigger:
            self.toggle_requested.emit()
