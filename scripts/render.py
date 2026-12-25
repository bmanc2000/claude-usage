"""Draw a design with sample data to a PNG file, without showing a window.

    .venv/Scripts/python scripts/render.py sliver dark out.png [--flat] [--measure tokens] [--state stale]

Uses Windows' own fonts and twice the size, over a plain background. Blur is left out: Windows adds it on screen.
"""

import argparse
import sys
from datetime import UTC, datetime, timedelta

from PySide6.QtCore import QPoint, QSize, Qt
from PySide6.QtGui import QImage, QPainter
from PySide6.QtWidgets import QApplication, QWidget

from claude_usage.config import Config
from claude_usage.details import gadget_details
from claude_usage.models import DayUsage, Split, Usage
from claude_usage.placement import Display, Edge, Rect
from claude_usage.pricing import quote
from claude_usage.ui import theme
from claude_usage.ui.designs import DESIGNS, get_design, has_ranges
from claude_usage.ui.flyout import Flyout
from claude_usage.ui.menu import StripMenu
from claude_usage.ui.state import Design, Measure, StripState, Theme
from claude_usage.ui.strip import Strip
from claude_usage.view_model import LimitRow, WidgetView, bar_color, empty_view, format_reset, window_label

NOW = datetime(2026, 12, 24, 19, 36, tzinfo=UTC)
BACKGROUND = "#2f7480"
SCALE = 2
MARGIN = 24
STATES = ("fresh", "stale", "high", "empty")
# Millions of tokens per day, as in the mockup: output, cache write, cache read. Fresh input is tiny in Claude Code.
# fmt: off
DAYS = (
    (0, 0, 0), (.35, 1.5, 46), (.4, 1.2, 70), (.05, .1, 3), (.1, .3, 11), (0, 0, 0), (0, 0, 0), (.22, .9, 20),
    (0, 0, 0), (0, 0, 0), (0, 0, 0), (.2, .8, 33), (.06, .4, 13), (0, 0, 0), (0, 0, 0), (.12, .3, 8), (.07, .2, 4),
    (.3, .9, 68), (.52, 1.4, 150), (0, 0, 0), (.1, .5, 9), (.15, .4, 12), (0, 0, 0), (.6, 2.5, 95), (1.1, 5.2, 190),
    (.5, 1.9, 84), (.2, .7, 22), (.4, 1.1, 31), (.3, 1.3, 26), (.8, 3, 49),
)
# fmt: on


def sample_usage(output: float, write: float, read: float) -> Usage:
    m = 1_000_000
    tokens = Split(round(output * m * 0.002), round(output * m), round(write * m), round(read * m))
    if not tokens.total:
        return Usage()
    cost = quote("claude-opus-5-6").price.cost(
        input=tokens.input,
        output=tokens.output,
        cache_write=tokens.cache_write,
        cache_write_1h=tokens.cache_write // 3,
        cache_read=tokens.cache_read,
    )
    haiku = tokens.total // 9
    families = {"Opus": (tokens.total - haiku, cost.total * 0.98), "Haiku": (haiku, cost.total * 0.02)}
    return Usage(tokens, cost, by_family=families)


def sample_limit(key: str, percent: float, resets_in: timedelta, age: timedelta) -> LimitRow:
    state = "stale" if age > timedelta(minutes=15) else "fresh"
    reset_text = format_reset(NOW + resets_in, NOW, None)
    color = bar_color(percent, Config())
    return LimitRow(
        key, *window_label(key), percent, color, reset_text, state, "statusline", NOW - age, NOW + resets_in
    )


def sample_view(state: str) -> WidgetView:
    if state == "empty":
        return empty_view(NOW)
    today = NOW.astimezone().date()
    usages = [Usage()] * 60 + [sample_usage(*amounts) for amounts in DAYS]
    usages[-10] = Usage(untyped_tokens=60_000_000)  # a day known only from older history
    days = [DayUsage(today - timedelta(days=89 - i), usage) for i, usage in enumerate(usages)]
    age = timedelta(minutes=47 if state == "stale" else 3)
    saturday = (NOW.astimezone() + timedelta(days=2)).replace(hour=2, minute=0) - NOW
    five, week = (100, 72) if state == "high" else (23, 64)
    limits = [
        sample_limit("five_hour", five, timedelta(hours=2, minutes=14), age),
        sample_limit("seven_day", week, saturday, age),
    ]
    if state == "high":
        limits.append(sample_limit("seven_day_sonnet", 88, saturday, age))
    return WidgetView(
        plan="Max plan",
        limits=limits,
        backup_error="Login token expired" if state == "stale" else None,
        today=usages[-1],
        week=sum(usages[-7:], Usage()),
        month=sum(usages[-30:], Usage()),
        usage_days=days,
        now=NOW,
        tokens_read_at=NOW - timedelta(seconds=40),
    )


def picture(window: QWidget) -> QImage:
    """The window as it would look, over the background."""
    whole = QImage((window.size() + QSize(2 * MARGIN, 2 * MARGIN)) * SCALE, QImage.Format.Format_ARGB32_Premultiplied)
    whole.fill(BACKGROUND)
    layer = QImage(window.size() * SCALE, QImage.Format.Format_ARGB32_Premultiplied)
    layer.setDevicePixelRatio(SCALE)
    layer.fill(Qt.GlobalColor.transparent)
    window.render(layer, QPoint(), window.rect(), window.RenderFlag.DrawChildren)
    layer.setDevicePixelRatio(1)
    p = QPainter(whole)
    p.drawImage(MARGIN * SCALE, MARGIN * SCALE, layer)
    p.end()
    return whole


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("design", type=Design, choices=list(DESIGNS))
    parser.add_argument("theme", type=Theme, choices=list(Theme))
    parser.add_argument("out")
    parser.add_argument("--flat", action="store_true", help="as on the top and bottom edges")
    parser.add_argument("--measure", type=Measure, choices=list(Measure), default=Measure.COST)
    parser.add_argument("--state", choices=STATES, default="fresh")
    parser.add_argument("--details", metavar="GADGET[:DAY]", help="draw the details of a gadget, or of an ISO date")
    parser.add_argument("--menu", action="store_true", help="draw the menu")
    options = parser.parse_args()

    app = QApplication(["render", "-platform", "windows"])
    view = sample_view(options.state)
    edge = Edge.TOP if options.flat else Edge.RIGHT
    state = StripState(design=options.design, theme=options.theme, edge=edge, measure=options.measure)
    design = get_design(state.design)
    if options.menu:
        window = StripMenu(state, DESIGNS, has_ranges(design, state))
        window.resize(window.sizeHint())
    elif options.details:
        gadget, _, day = options.details.partition(":")
        details = gadget_details(gadget, day, view, design.chart_days(state))
        if details is None:
            parser.error(f"nothing to say about {options.details}")
        window = Flyout()
        window.set_appearance(state.theme, theme.FLYOUT_OPACITY, blurred=False)
        window.show_details(details)
    else:
        area = Rect(0, 0, 4000, 4000)
        window = Strip(lambda: (Display("sample", area, area, primary=True),))
        window.set_glass(Config().opacity, blurred=False)
        window.set_state(state)
        window.show_view(view)
    saved = picture(window).save(options.out)
    window.close()
    app.quit()
    if not saved:
        parser.error(f"could not write {options.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
