"""Stacked daily token bars by model family, drawn with QPainter."""

from typing import override

from PySide6.QtCore import QEvent, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QPainter
from PySide6.QtWidgets import QToolTip, QWidget

from claude_usage.models import FAMILIES, DailyTokens
from claude_usage.ui import theme
from claude_usage.view_model import format_tokens

_PLOT_HEIGHT = 104  # bars and gridlines
_AXIS_HEIGHT = 16  # date labels under the bars
_LEGEND_HEIGHT = 20
_HEADROOM = 1.15
_WEEKDAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
_TYPES = (("input", "Input"), ("output", "Output"), ("cache_read", "Cache read"), ("cache_write", "Cache write"))


def _total(d: DailyTokens) -> int:
    return sum(d.by_family.values())


class TokenChart(QWidget):
    """One stacked bar per day; hover a bar for its date, total and split by token type."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._days: list[DailyTokens] = []
        self.setFixedHeight(_PLOT_HEIGHT + _AXIS_HEIGHT + _LEGEND_HEIGHT)

    def set_days(self, days: list[DailyTokens]) -> None:
        self._days = list(days)
        self.update()

    def legend_families(self) -> list[str]:
        """Families with tokens somewhere in range, in drawing order."""
        return [f for f in FAMILIES if any(d.by_family.get(f, 0) for d in self._days)]

    def _bar_width(self) -> float:
        return self.width() / len(self._days)

    def bar_at(self, x: int) -> DailyTokens | None:
        """The day under horizontal position ``x``, or None."""
        if not self._days or x < 0 or x >= self.width():
            return None
        return self._days[min(int(x / self._bar_width()), len(self._days) - 1)]

    def tooltip_for(self, index: int) -> str:
        d = self._days[index]
        lines = [f"{_WEEKDAYS[d.day.weekday()]} {_MONTHS[d.day.month - 1]} {d.day.day}: {format_tokens(_total(d))}"]
        if d.by_type is not None:
            lines += [f"{name}: {format_tokens(d.by_type.get(key, 0))}" for key, name in _TYPES]
        return "\n".join(lines)

    @override
    def event(self, e: QEvent) -> bool:
        if e.type() == QEvent.Type.ToolTip:
            pos = e.pos()
            day = self.bar_at(pos.x()) if pos.y() < _PLOT_HEIGHT else None
            if day is None:
                QToolTip.hideText()
            else:
                QToolTip.showText(e.globalPos(), self.tooltip_for(self._days.index(day)), self)
            return True
        return super().event(e)

    @override
    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        small = QFont(self.font())
        small.setPixelSize(9)
        p.setFont(small)
        w = self.width()
        dim = QColor(theme.DIM)

        if not self._days or not any(_total(d) for d in self._days):
            p.setPen(dim)
            p.drawText(QRectF(0, 0, w, _PLOT_HEIGHT), Qt.AlignmentFlag.AlignCenter, "No token data yet")
            self._paint_dates(p, dim)
            return

        top = max(_total(d) for d in self._days) * _HEADROOM
        for t in (0.5, 1.0):
            y = round(_PLOT_HEIGHT * (1 - t)) + 0.5
            p.setPen(QColor(theme.LINE))
            p.drawLine(0, y, w, y)
            p.setPen(dim)
            p.drawText(QRectF(0, y + 1, w - 2, 12), Qt.AlignmentFlag.AlignRight, format_tokens(int(top * t)))

        bw = self._bar_width()
        p.setPen(Qt.PenStyle.NoPen)
        for i, d in enumerate(self._days):
            x = i * bw + 1
            bar_w = max(bw - 2, 1)
            base = float(_PLOT_HEIGHT)
            for fam in FAMILIES:
                h = _PLOT_HEIGHT * d.by_family.get(fam, 0) / top
                if h <= 0:
                    continue
                p.setBrush(QColor(theme.FAMILY_COLORS[fam]))
                p.drawRoundedRect(QRectF(x, base - h, bar_w, h), 1, 1)
                base -= h

        self._paint_dates(p, dim)
        self._paint_legend(p)

    def _paint_dates(self, p: QPainter, color: QColor) -> None:
        if not self._days:
            return
        n = len(self._days)
        bw = self._bar_width()
        y = _PLOT_HEIGHT + 2
        p.setPen(color)
        rect_w = 40.0
        for i, align in ((0, Qt.AlignmentFlag.AlignLeft), ((n - 1) // 2, Qt.AlignmentFlag.AlignHCenter)):
            cx = i * bw + bw / 2
            x = 0 if align == Qt.AlignmentFlag.AlignLeft else cx - rect_w / 2
            p.drawText(QRectF(x, y, rect_w, 12), align, f"{self._days[i].day:%m-%d}")
        p.drawText(
            QRectF(self.width() - rect_w, y, rect_w, 12), Qt.AlignmentFlag.AlignRight, f"{self._days[-1].day:%m-%d}"
        )

    def _paint_legend(self, p: QPainter) -> None:
        font = QFont(self.font())
        font.setPixelSize(11)
        p.setFont(font)
        metrics = p.fontMetrics()
        x = 0.0
        y = _PLOT_HEIGHT + _AXIS_HEIGHT + 6
        for fam in self.legend_families():
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(theme.FAMILY_COLORS[fam]))
            p.drawRoundedRect(QRectF(x, y + 2, 8, 8), 2, 2)
            p.setPen(QColor(theme.DIM))
            p.drawText(QRectF(x + 13, y - 2, 100, 16), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, fam)
            x += 13 + metrics.horizontalAdvance(fam) + 12
