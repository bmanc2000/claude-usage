"""Colors, sizes and fonts from the approved mockup."""

from PySide6.QtGui import QFont

BG = "#1b1b1f"
PANEL = "#232328"
LINE = "#33333a"
TRACK = "#2e2e35"
BORDER = "#ffffff14"
TEXT = "#ececf1"
DIM = "#9a9aa6"
OK = "#5fb98b"
WARN = "#e5b454"
BAD = "#e5645a"
BAR_COLORS = {"ok": OK, "warn": WARN, "bad": BAD}
FAMILY_COLORS = {
    "Opus": "#d97757",
    "Sonnet": "#b48ead",
    "Haiku": "#7aa2f7",
    "Fable": "#5fb9b0",
    "Other": "#7d7d8a",
}

FULL_WIDTH = 340
COMPACT_WIDTH = 220
RADIUS = 10


def base_font() -> QFont:
    font = QFont()
    font.setFamilies(["Segoe UI Variable", "Segoe UI"])
    font.setPixelSize(13)
    return font
