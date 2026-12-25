"""What the user chose in the app, and where the strip is. Kept in ``state.json``. No Qt here."""

import dataclasses
import json
import logging
import math
from dataclasses import dataclass, replace
from enum import StrEnum
from typing import TYPE_CHECKING

from claude_usage.placement import Edge, display_at

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence
    from pathlib import Path

    from claude_usage.placement import Display

log = logging.getLogger(__name__)

RANGES = (7, 30, 90)


class Design(StrEnum):
    SLIVER = "sliver"
    PANELS = "panels"
    DIALS = "dials"
    WIDE = "wide"


class Layer(StrEnum):
    TOP = "top"
    BEHIND = "behind"


class Theme(StrEnum):
    DARK = "dark"
    LIGHT = "light"


class Measure(StrEnum):
    COST = "cost"
    TOKENS = "tokens"


@dataclass(frozen=True, slots=True)
class StripState:
    """Field names are the names in the file; each default decides which values are accepted."""

    design: Design = Design.SLIVER
    display: str = ""  # hardware identity; empty means the main display
    edge: Edge = Edge.RIGHT
    along: float = 0.0  # place along the edge, as a share of the room to slide: 0 and 1 are the corners
    x: int = 0  # floating position from the display's top left corner
    y: int = 0
    layer: Layer = Layer.TOP
    theme: Theme = Theme.DARK
    measure: Measure = Measure.COST
    range_days: int = 30


def load_state(path: Path, displays: Sequence[Display] = ()) -> StripState:
    """Read the file. Anything missing or invalid gets its default. ``displays`` is needed for an older file."""
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return StripState()
    except (OSError, ValueError, RecursionError) as e:
        log.warning("Could not read %s (%s); using defaults", path, e)
        return StripState()
    if not isinstance(raw, dict):
        log.warning("Ignoring %s: not an object", path)
        return StripState()
    return _read(raw) if "edge" in raw else migrate(raw, displays)


def migrate(raw: Mapping[str, object], displays: Sequence[Display]) -> StripState:
    """The state in a file of version 1.0.3 or older: ``x``, ``y`` (on the whole desktop), ``compact``, ``pinned``,
    ``range_days``. Without displays, the main one is assumed: it starts at 0, 0.
    """
    state = replace(_read(raw), layer=Layer.TOP)
    try:
        x, y = (_convert(name, 0, raw[name]) for name in ("x", "y"))
    except KeyError, ValueError, TypeError:
        return replace(state, x=0, y=0)
    if not displays:
        return replace(state, edge=Edge.FLOAT)
    display = display_at(displays, x, y)
    return replace(state, edge=Edge.FLOAT, display=display.identity, x=x - display.area.x, y=y - display.area.y)


def save_state(path: Path, state: StripState) -> None:
    """Replace the file in one step, so a crash can't leave half a file. A failure is logged."""
    temporary = path.with_name(path.name + ".tmp")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary.write_text(json.dumps(dataclasses.asdict(state), indent=2), encoding="utf-8")
        temporary.replace(path)
    except OSError as e:
        log.warning("Could not save %s (%s)", path, e)


def _read(raw: Mapping[str, object]) -> StripState:
    values = {}
    for f in dataclasses.fields(StripState):
        if f.name in raw:
            try:
                values[f.name] = _convert(f.name, f.default, raw[f.name])
            except ValueError, TypeError, OverflowError:
                log.warning("Ignoring %s = %.80r in the saved state", f.name, raw[f.name])
    return StripState(**values)


def _convert(name: str, default: object, value: object) -> object:
    if isinstance(default, StrEnum):
        return type(default)(value)
    if isinstance(default, float):
        if isinstance(value, bool) or not isinstance(value, int | float) or not math.isfinite(value):
            raise TypeError(value)
        if not 0 <= value <= 1:
            raise ValueError(value)
        return float(value)
    if type(value) is not type(default):  # exact, so true is not taken for 1
        raise TypeError(value)
    if name == "range_days" and value not in RANGES:
        raise ValueError(value)
    if isinstance(value, int) and not -(2**31) <= value < 2**31:  # Windows coordinates are 32-bit
        raise ValueError(value)
    return value
