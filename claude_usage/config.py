"""User settings in ``config.toml``; created with defaults on first run."""

import dataclasses
import logging
import math
import tomllib
from dataclasses import dataclass
from typing import TYPE_CHECKING

from claude_usage import paths

if TYPE_CHECKING:
    from pathlib import Path

log = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class Config:
    backup_source: bool = True
    ingest_interval_s: int = 60
    backup_interval_s: int = 300
    backup_model_interval_s: int = 900
    statusline_fresh_s: int = 600
    stale_after_s: int = 900
    # Float literals on purpose: load_config takes each field's type from its default, so 72.5 is accepted.
    warn_pct: float = 60.0
    crit_pct: float = 85.0
    opacity: float = 0.6
    blur: bool = True


_HELP = {
    "backup_source": "Ask Anthropic directly for limits when the status line data is old (undocumented endpoint)",
    "ingest_interval_s": "Seconds between scans of Claude Code's session logs (minimum 10)",
    "backup_interval_s": (
        "Seconds between backup checks while status line data is older than statusline_fresh_s (minimum 60)"
    ),
    "backup_model_interval_s": "Seconds between backup checks while per-model weekly rows are shown (minimum 60)",
    "statusline_fresh_s": "Status line data younger than this many seconds counts as fresh (minimum 60)",
    "stale_after_s": "Limit data older than this many seconds is marked stale (minimum 60)",
    "warn_pct": "Bars turn amber at this percentage (0-100, at most crit_pct)",
    "crit_pct": "Bars turn red at this percentage (0-100)",
    "opacity": "Opacity of the glass, from 0.1 (almost see-through) to 1.0 (solid); text stays solid. Applies on save",
    "blur": "Blur what is behind the glass (Windows 11; visible when opacity is below 1.0). Applies on save",
}

# Smaller values are raised to these, so a 0 can't make a timer spin.
MINIMUMS = {
    "ingest_interval_s": 10,
    "backup_interval_s": 60,
    "backup_model_interval_s": 60,
    "statusline_fresh_s": 60,
    "stale_after_s": 60,
}
_PERCENTAGES = ("warn_pct", "crit_pct")
OPACITY_RANGE = (0.1, 1.0)  # below 0.1 the window is barely visible, and fully clear pixels don't take clicks


def _toml_value(v: object) -> str:
    if isinstance(v, bool):
        return "true" if v else "false"
    return repr(v)


def _setting_lines(f: dataclasses.Field) -> list[str]:
    return [f"# {_HELP[f.name]}", f"{f.name} = {_toml_value(f.default)}", ""]


def _default_text() -> str:
    lines = ["# claude-usage settings. Delete a line to go back to its default.", ""]
    for f in dataclasses.fields(Config):
        lines.extend(_setting_lines(f))
    return "\n".join(lines)


def _append_missing(path: Path, text: str, raw: dict[str, object]) -> None:
    """Add settings the file doesn't mention yet (for example ones added in a newer version), with their help.

    They go before the first ``[table]``, since keys after a table header belong to that table, and the file
    keeps its line endings. Existing lines are never changed.
    """
    missing = [f for f in dataclasses.fields(Config) if f.name not in raw]
    if not missing:
        return
    newline = "\r\n" if "\r\n" in text else "\n"
    lines = text.splitlines()
    block = [line for f in missing for line in _setting_lines(f)]
    table = next((i for i, line in enumerate(lines) if line.lstrip().startswith("[")), None)
    if table is None:
        lines = [*lines, *([""] if lines and lines[-1].strip() else []), *block[:-1]]
    else:
        lines = [*lines[:table], *block, *lines[table:]]
    try:
        path.write_text(newline.join(lines) + newline, encoding="utf-8", newline="")
    except OSError as e:
        log.warning("Could not add new settings to %s (%s)", path, e)


def _accepts(expected: type, value: object) -> bool:
    if expected is bool:
        return isinstance(value, bool)
    if expected is int:
        return isinstance(value, int) and not isinstance(value, bool)
    if expected is float:
        return isinstance(value, int | float) and not isinstance(value, bool)
    return False


def load_config(path: Path | None = None) -> Config:
    """Read settings, creating the file with defaults if missing. Bad values fall back to defaults."""
    path = path or paths.config_path()
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(_default_text(), encoding="utf-8")
        return Config()
    try:
        text = path.read_text(encoding="utf-8-sig", newline="")  # keep CRLF, so appended settings match
        raw = tomllib.loads(text)
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as e:
        log.warning("Could not read %s (%s); using defaults", path, e)
        return Config()
    _append_missing(path, text, raw)
    values: dict[str, object] = {}
    for f in dataclasses.fields(Config):
        if f.name not in raw:
            continue
        expected = type(f.default)
        if _accepts(expected, raw[f.name]):
            values[f.name] = expected(raw[f.name])
        else:
            log.warning("Ignoring %s = %r in %s: expected %s", f.name, raw[f.name], path, expected.__name__)
    return _limit(values, path)


def _limit(values: dict[str, object], path: Path) -> Config:
    """Raise timings to their minimums, clamp percentages to 0-100 and opacity to its range, logging each change."""
    for name, floor in MINIMUMS.items():
        value = values.get(name)
        if isinstance(value, int) and value < floor:
            log.warning("Raising %s = %r in %s to its minimum %s", name, value, path, floor)
            values[name] = floor
    for name in _PERCENTAGES:
        value = values.get(name)
        if isinstance(value, int | float) and not 0 <= value <= 100:
            clamped = min(max(value, 0), 100)
            log.warning("Limiting %s = %r in %s to %s (allowed 0-100)", name, value, path, clamped)
            values[name] = clamped
    low, high = OPACITY_RANGE
    value = values.get("opacity")
    if isinstance(value, float) and not math.isfinite(value):
        log.warning("Ignoring opacity = %r in %s: not a number; using the default", value, path)
        del values["opacity"]
        value = None
    if isinstance(value, int | float) and not low <= value <= high:
        clamped = min(max(float(value), low), high)
        log.warning("Limiting opacity = %r in %s to %s (allowed %s-%s)", value, path, clamped, low, high)
        values["opacity"] = clamped
    cfg = Config(**values)
    if cfg.warn_pct > cfg.crit_pct:
        log.warning(
            "warn_pct = %s is above crit_pct = %s in %s; using the defaults for both", cfg.warn_pct, cfg.crit_pct, path
        )
        # Not Config.warn_pct: with slots=True that is the slot descriptor, not the default.
        defaults = Config()
        cfg = dataclasses.replace(cfg, warn_pct=defaults.warn_pct, crit_pct=defaults.crit_pct)
    return cfg
