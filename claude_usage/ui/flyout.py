"""The pop-out beside a gadget: its numbers in words. Laid out as ``#fly`` in the mockup."""

from itertools import zip_longest
from typing import TYPE_CHECKING, override

from PySide6.QtCore import Signal

from claude_usage.ui import theme as themes
from claude_usage.ui.designs.base import Box, Drawing, Shape, Text, baseline, paint
from claude_usage.ui.glass import GlassWindow
from claude_usage.ui.painting import painting
from claude_usage.win32.glass import Shape as Pane

if TYPE_CHECKING:
    from PySide6.QtCore import QEvent

    from claude_usage.details import Details, Table

_LEFT, _TOP, _RADIUS = 14, 12, 10
_SIZE = 13
_LINE = _SIZE * 1.45
_ROW = _LINE + 4
_COLUMN_GAP = 16
_SWATCH, _SWATCH_GAP = 8, 7
_TABLE_GAP = 8
_FOOTNOTE_GAP = 7
_FOOTNOTE_WIDTH = 330


class Flyout(GlassWindow):
    entered = Signal()
    left = Signal()

    def __init__(self) -> None:
        super().__init__("Claude usage details", shadow=True)
        self.drawing = Drawing(1, 1, ())

    def show_details(self, details: Details) -> None:
        # While it is open it only gets wider, so that it does not twitch with every number.
        drawing = draw_details(details, self.drawing.width if self.isVisible() else 0)
        if drawing == self.drawing:
            return
        self.drawing = drawing
        self.setFixedSize(round(drawing.width), round(drawing.height))
        self.set_panes((Pane(0, 0, self.width(), self.height(), _RADIUS),))
        self.update()

    @override
    def paintEvent(self, _event) -> None:
        with painting(self) as p:
            self.paint_glass(p)
            paint(p, self.drawing.shapes, self.theme)

    @override
    def enterEvent(self, _event) -> None:
        self.entered.emit()

    @override
    def leaveEvent(self, _event: QEvent) -> None:
        self.left.emit()


# --- layout -----------------------------------------------------------------------------------


def draw_details(details: Details, least_width: float = 0) -> Drawing:
    shapes: list[Shape] = [Text(_LEFT, baseline(_TOP, _LINE, _SIZE), details.title, size=_SIZE, weight=600)]
    inner = _width(details.title, 600)
    y = _TOP + _LINE
    gap = 6
    for table in (details.table, details.second):
        if table is not None and (table.rows or table.header):
            more, width, height = _draw_table(table, y + gap)
            shapes += more
            inner = max(inner, width)
            y += gap + height
            gap = _TABLE_GAP
    if details.footnote:
        y += _FOOTNOTE_GAP
        for line in wrap(details.footnote, _FOOTNOTE_WIDTH):
            shapes.append(Text(_LEFT, baseline(y, _LINE, _SIZE), line, "dim", _SIZE))
            inner = max(inner, _width(line))
            y += _LINE
    return Drawing(max(least_width, inner + 2 * _LEFT), y + _TOP, tuple(shapes))


def _draw_table(table: Table, top: float) -> tuple[list[Shape], float, float]:
    """Its shapes, width and height. The first column is on the left; the others line up on the right."""
    # Cells, their color, weight and swatch
    lines = [(table.header, "dim", 400, "")] if table.header else []
    lines += [(r.cells, "ink", 600 if r.total else 400, r.swatch) for r in table.rows]

    def cell_width(column: int, text: str, weight: int, swatch: str) -> float:
        before = _COLUMN_GAP if column else (_SWATCH + _SWATCH_GAP if swatch else 0)
        return before + _width(text, weight)

    widths = [
        max(cell_width(i, text, weight, swatch) for text, (_, _, weight, swatch) in zip(column, lines, strict=True))
        for i, column in enumerate(zip_longest(*(cells for cells, *_ in lines), fillvalue=""))
    ]
    whole = sum(widths)
    shapes: list[Shape] = []
    first_row = len(lines) - len(table.rows)
    for i, (cells, color, weight, swatch) in enumerate(lines):
        y = top + i * _ROW
        base = baseline(y + 2, _LINE, _SIZE)
        if i >= first_row and table.rows[i - first_row].total:
            shapes.append(Box(_LEFT, y, whole, 1, "track"))
        if swatch:
            shapes.append(Box(_LEFT, base - _SWATCH, _SWATCH, _SWATCH, swatch, 1, 2))
        for column, cell in enumerate(cells):
            if column:
                shapes.append(Text(_LEFT + sum(widths[: column + 1]), base, cell, color, _SIZE, weight, "right"))
            else:
                x = _LEFT + (_SWATCH + _SWATCH_GAP if swatch else 0)
                shapes.append(Text(x, base, cell, color, _SIZE, weight))
    return shapes, whole, len(lines) * _ROW


def wrap(text: str, width: float) -> list[str]:
    """The lines of ``text``. A single word that is wider than ``width`` stays whole."""
    lines = []
    for paragraph in text.splitlines():
        line = ""
        for word in paragraph.split():
            longer = f"{line} {word}" if line else word
            if line and _width(longer) > width:
                lines.append(line)
                line = word
            else:
                line = longer
        lines.append(line)
    return lines


def _width(text: str, weight: int = 400) -> float:
    return themes.text_width(text, _SIZE, weight)
