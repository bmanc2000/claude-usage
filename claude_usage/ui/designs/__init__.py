"""The designs to choose from."""

from dataclasses import replace
from typing import TYPE_CHECKING

from claude_usage.ui.designs.dials import Dials
from claude_usage.ui.designs.panels import Panels
from claude_usage.ui.designs.sliver import Sliver
from claude_usage.ui.designs.wide import Wide
from claude_usage.ui.state import RANGES
from claude_usage.ui.state import Design as DesignId

if TYPE_CHECKING:
    from claude_usage.ui.designs.base import Design
    from claude_usage.ui.state import StripState

DESIGNS: dict[DesignId, Design] = {
    DesignId.SLIVER: Sliver(),
    DesignId.PANELS: Panels(),
    DesignId.DIALS: Dials(),
    DesignId.WIDE: Wide(),
}


def get_design(name: DesignId) -> Design:
    """Raises ``KeyError`` for a design that isn't there yet."""
    return DESIGNS[name]


def has_ranges(design: Design, state: StripState) -> bool:
    """Whether the chosen chart range makes a difference in this design."""
    return len({design.chart_days(replace(state, range_days=days)) for days in RANGES}) > 1
