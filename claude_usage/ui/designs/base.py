"""The design interface, and the shapes a design is drawn with.

A design does not paint. It describes a gadget as a list of shapes, as the mockup does with SVG, and ``paint`` draws
them. Two lists can be compared, so the strip knows exactly which gadgets look different from a second ago.
"""

import math
from dataclasses import dataclass
from typing import TYPE_CHECKING, Protocol

from PySide6.QtCore import QLineF, QPointF, QRectF, Qt
from PySide6.QtGui import QPainter, QPen, QPolygonF

from claude_usage.ui import theme as themes
from claude_usage.win32.glass import Shape as Pane

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

    from claude_usage.ui.state import StripState, Theme
    from claude_usage.view_model import WidgetView

PANE_GAP = 6  # between separate panes


@dataclass(frozen=True, slots=True)
class Box:
    x: float
    y: float
    width: float
    height: float
    color: str
    opacity: float = 1
    radius: float = 0


@dataclass(frozen=True, slots=True)
class Circle:
    x: float
    y: float
    radius: float
    color: str
    line: float = 0  # thickness of the outline; 0 fills the circle


@dataclass(frozen=True, slots=True)
class Arc:
    """Part of a circle. Degrees run clockwise from the top."""

    x: float
    y: float
    radius: float
    start: float
    end: float
    color: str
    width: float
    round: bool = True  # the ends, which then reach past start and end by half the width


@dataclass(frozen=True, slots=True)
class Line:
    x1: float
    y1: float
    x2: float
    y2: float
    color: str
    width: float
    opacity: float = 1
    round: bool = False


@dataclass(frozen=True, slots=True)
class Path:
    points: tuple[tuple[float, float], ...]
    color: str
    opacity: float = 1
    line: float = 0  # thickness; 0 fills the outline


@dataclass(frozen=True, slots=True)
class Text:
    x: float
    y: float  # of the baseline
    text: str
    color: str = "ink"
    size: int = 11
    weight: int = 400
    align: str = "left"  # which part of the text is at x: left, center or right
    spacing: float = 0
    lead: str = ""  # drawn before the text, in its own color
    lead_color: str = ""

    @property
    def width(self) -> float:
        return themes.text_width(self.lead + self.text, self.size, self.weight, self.spacing)


type Shape = Arc | Box | Circle | Line | Path | Text


@dataclass(frozen=True, slots=True)
class Zone:
    """A part of a drawing that is pointed at and clicked by itself, such as a day in a chart."""

    x: float
    y: float
    width: float
    height: float
    key: str

    def contains(self, x: float, y: float) -> bool:
        return self.x <= x < self.x + self.width and self.y <= y < self.y + self.height


@dataclass(frozen=True, slots=True)
class Drawing:
    width: float
    height: float
    shapes: tuple[Shape, ...]
    zones: tuple[Zone, ...] = ()


@dataclass(frozen=True, slots=True)
class Place:
    """Where a gadget is, with the glass around it if it has its own pane."""

    gadget: str
    x: float
    y: float
    width: float
    height: float
    inset: float = 0  # from there to the gadget's drawing


@dataclass(frozen=True, slots=True)
class Layout:
    width: float
    height: float
    places: tuple[Place, ...]
    panes: tuple[Pane, ...]  # the glass behind the gadgets


class Design(Protocol):
    thickness: int  # when upright

    def gadgets(self, view: WidgetView, state: StripState) -> Sequence[str]:
        """The ids of the gadgets, from first to last."""
        ...

    def draw(self, gadget: str, vertical: bool, view: WidgetView, state: StripState) -> Drawing | None:
        """The gadget's size and shapes, or ``None`` if there is nothing to show in it."""
        ...

    def arrange(self, drawings: Sequence[tuple[str, Drawing]], vertical: bool) -> Layout: ...

    def chart_days(self, state: StripState) -> int:
        """How many days its chart shows."""
        ...


def paint(p: QPainter, shapes: Sequence[Shape], theme: Theme) -> None:
    p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.TextAntialiasing)
    for s in shapes:
        match s:
            case Box():
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(themes.color(theme, s.color, s.opacity))
                p.drawRoundedRect(QRectF(s.x, s.y, s.width, s.height), s.radius, s.radius)
            case Text():
                _paint_text(p, s, theme)
            case Line():
                cap = Qt.PenCapStyle.RoundCap if s.round else Qt.PenCapStyle.FlatCap
                p.setPen(QPen(themes.color(theme, s.color, s.opacity), s.width, Qt.PenStyle.SolidLine, cap))
                p.drawLine(QLineF(s.x1, s.y1, s.x2, s.y2))
            case Arc():
                cap = Qt.PenCapStyle.RoundCap if s.round else Qt.PenCapStyle.FlatCap
                p.setPen(QPen(themes.color(theme, s.color), s.width, Qt.PenStyle.SolidLine, cap))
                p.setBrush(Qt.BrushStyle.NoBrush)
                box = QRectF(s.x - s.radius, s.y - s.radius, 2 * s.radius, 2 * s.radius)
                # Qt counts sixteenths of a degree, counterclockwise from the right.
                p.drawArc(box, round((90 - s.start) * 16), round((s.start - s.end) * 16))
            case Circle():
                _outline_or_fill(p, s.color, 1, s.line, theme)
                p.drawEllipse(QPointF(s.x, s.y), s.radius, s.radius)
            case Path():
                _outline_or_fill(p, s.color, s.opacity, s.line, theme)
                points = QPolygonF([QPointF(x, y) for x, y in s.points])
                if s.line:
                    p.drawPolyline(points)
                else:
                    p.drawPolygon(points)


def paint_pane(p: QPainter, pane: Pane, theme: Theme, opacity: float) -> None:
    """One piece of glass: the tint, and a bright line just inside its edge."""
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(themes.color(theme, "tint", opacity))
    p.drawRoundedRect(QRectF(pane.x, pane.y, pane.width, pane.height), pane.radius, pane.radius)
    p.setPen(QPen(themes.color(theme, "edge"), 1))
    p.setBrush(Qt.BrushStyle.NoBrush)
    radius = max(pane.radius - 0.5, 0)
    p.drawRoundedRect(QRectF(pane.x + 0.5, pane.y + 0.5, pane.width - 1, pane.height - 1), radius, radius)


def _outline_or_fill(p: QPainter, color: str, opacity: float, line: float, theme: Theme) -> None:
    c = themes.color(theme, color, opacity)
    if line:
        flat, joined = Qt.PenCapStyle.FlatCap, Qt.PenJoinStyle.RoundJoin
        p.setPen(QPen(c, line, Qt.PenStyle.SolidLine, flat, joined))
        p.setBrush(Qt.BrushStyle.NoBrush)
    else:
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(c)


def _paint_text(p: QPainter, s: Text, theme: Theme) -> None:
    p.setFont(themes.font(s.size, s.weight, s.spacing))
    x = s.x
    if s.align != "left":
        x -= s.width / (2 if s.align == "center" else 1)
    if s.lead:
        _paint_words(p, QPointF(x, s.y), s.lead, s.lead_color, theme)
        x += themes.text_width(s.lead, s.size, s.weight, s.spacing)
    _paint_words(p, QPointF(x, s.y), s.text, s.color, theme)


def _paint_words(p: QPainter, at: QPointF, text: str, color: str, theme: Theme) -> None:
    for c in themes.text_colors(theme, color):
        p.setPen(c)
        p.drawText(at, text)


# --- parts used by several gadgets ------------------------------------------------------------


def separate_panes(
    drawings: Sequence[tuple[str, Drawing]], vertical: bool, padding: float, radius: Callable[[str], float]
) -> Layout:
    """Each gadget on glass of its own, with gaps between them."""
    at = across = 0.0
    places = []
    for gadget, d in drawings:
        width, height = d.width + 2 * padding, d.height + 2 * padding
        places.append(Place(gadget, 0 if vertical else at, at if vertical else 0, width, height, padding))
        at += (height if vertical else width) + PANE_GAP
        across = max(across, width if vertical else height)
    length = max(at - PANE_GAP, 1)
    across = max(across, 1)
    panes = tuple(Pane(p.x, p.y, p.width, p.height, radius(p.gadget)) for p in places)
    return Layout(*((across, length) if vertical else (length, across)), tuple(places), panes)


def head(width: float, label: str, value: str) -> list[Shape]:
    return [Text(0, 10, label, "dim"), Text(width, 10, value, weight=600, align="right")]


def baseline(top: float, line: float, size: int) -> float:
    """Where a browser puts the baseline of a line of Segoe UI: the text's height is centered in the line."""
    # In half pixels, which is what the mockup was compared at.
    ascent, descent = round(size * 2 * 1.079), round(size * 2 * 0.251)
    return top + (math.floor((line * 2 - ascent - descent) / 2) + ascent) / 2


def bar(x: float, y: float, width: float, height: float, share: float | None, color: str = "load") -> list[Shape]:
    """A track filled to ``share`` (0 to 1); only the track if that is unknown."""
    track = Box(x, y, width, height, "track", 1, height / 2)
    if share is None:
        return [track]
    filled = round(min(max(height, width * share), width), 1)
    return [track, Box(x, y, filled, height, color, 1, height / 2)]
