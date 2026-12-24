"""Pure functions turning database state plus the current time into what the UI shows.

All user-visible copy lives here. ``tz`` arguments default to the system's local zone (None).
"""

from dataclasses import dataclass
from datetime import datetime, timedelta, tzinfo
from typing import TYPE_CHECKING, Literal

from claude_usage import store

if TYPE_CHECKING:
    import sqlite3

    from claude_usage.config import Config
    from claude_usage.models import DailyTokens, LimitSnapshot

type Color = Literal["ok", "warn", "bad"]
type RowState = Literal["fresh", "stale", "reset", "empty"]

_ALWAYS_SHOWN = ("five_hour", "seven_day")
_LABELS = {
    "five_hour": ("Current session (5-hour)", "5-hour"),
    "seven_day": ("Weekly · all models", "Weekly"),
}
_SOURCE_NAMES = {"statusline": "status line", "api": "backup"}
_WEEKDAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
_EMPTY_TEXT = "No data yet · open Claude Code"
_RESET_TEXT = "reset — waiting for new data"
REFRESH_FAILED_TEXT = "Couldn't refresh — see widget.log"
_WEEK_DAYS = 7
_MONTH_DAYS = 30


@dataclass(frozen=True, slots=True)
class LimitRow:
    """One plan-limit window. ``used_pct`` is None when there is no current number to show."""

    key: str
    label: str
    short_label: str
    used_pct: float | None
    color: Color
    reset_text: str
    state: RowState
    source: str | None
    captured_at: datetime | None


@dataclass(frozen=True, slots=True)
class LastPoll:
    """The last successful backup poll: when it ran and which windows it returned."""

    at: datetime
    windows: frozenset[str]


@dataclass(frozen=True, slots=True)
class Tiles:
    """Token totals for today and for the last 7 and 30 local days, today included."""

    today: int
    week: int
    month: int


@dataclass(frozen=True, slots=True)
class WidgetView:
    """Everything the widget renders."""

    plan: str | None
    limits: list[LimitRow]
    tiles: Tiles
    days: list[DailyTokens]
    footer_limits: str
    footer_tokens: str
    backup_error: str | None
    stale: bool


def format_tokens(n: int) -> str:
    """Compact token count: ``999``, ``12.3K``, ``4.5M``, ``1.2B``."""
    if n < 1000:
        return str(n)
    value = n / 1000
    for unit in ("K", "M"):
        text = f"{value:.1f}"
        if float(text) < 1000:
            return f"{text}{unit}"
        value /= 1000
    return f"{value:.1f}B"


def _clock(local: datetime) -> str:
    # Built by hand: Windows strftime has no "%-I", and names must not follow the locale.
    return f"{local.hour % 12 or 12}:{local.minute:02d} {'AM' if local.hour < 12 else 'PM'}"


def format_reset(resets_at: datetime, now: datetime, tz: tzinfo | None) -> str:
    """When a window resets: a countdown under 24 hours away, else the weekday and time."""
    left = resets_at - now
    if left <= timedelta(0):
        return _RESET_TEXT
    local = resets_at.astimezone(tz)
    if left >= timedelta(hours=24):
        return f"Resets {_WEEKDAYS[local.weekday()]} {_clock(local)}"
    hours, minutes = divmod(int(left.total_seconds()) // 60, 60)
    duration = f"{hours}h {minutes}m" if hours else f"{minutes}m"
    return f"Resets in {duration} · {_clock(local)}"


def format_age(seconds: float) -> str:
    """How long ago something happened: ``just now``, ``3 min ago``, ``2h ago``."""
    if seconds < 60:
        return "just now"
    if seconds < 3600:
        return f"{int(seconds // 60)} min ago"
    return f"{int(seconds // 3600)}h ago"


def format_old(seconds: float) -> str:
    """The age of a stale row: ``47 min old``, ``2h old``."""
    if seconds < 3600:
        return f"{int(seconds // 60)} min old"
    return f"{int(seconds // 3600)}h old"


def window_label(key: str) -> tuple[str, str]:
    """The full and short label of a limit window."""
    if key in _LABELS:
        return _LABELS[key]
    if key.startswith("seven_day_"):
        label = f"Weekly · {key.removeprefix('seven_day_').replace('_', ' ').title()}"
    else:
        label = key.replace("_", " ").title()
    return label, label


def bar_color(pct: float, cfg: Config) -> Color:
    if pct >= cfg.crit_pct:
        return "bad"
    return "warn" if pct >= cfg.warn_pct else "ok"


def _limit_row(key: str, snap: LimitSnapshot | None, now: datetime, cfg: Config, tz: tzinfo | None) -> LimitRow:
    label, short_label = window_label(key)
    if snap is None:
        return LimitRow(key, label, short_label, None, "ok", _EMPTY_TEXT, "empty", None, None)
    used_pct: float | None = snap.used_pct
    reset_text = "" if snap.resets_at is None else format_reset(snap.resets_at, now, tz)
    state: RowState
    if snap.resets_at is not None and snap.resets_at <= now:
        state, used_pct = "reset", None
    elif (now - snap.captured_at).total_seconds() > cfg.stale_after_s:
        state = "stale"
        old = format_old((now - snap.captured_at).total_seconds())
        reset_text = f"{reset_text} · {old}" if reset_text else old
    else:
        state = "fresh"
    color = "ok" if used_pct is None else bar_color(used_pct, cfg)
    return LimitRow(key, label, short_label, used_pct, color, reset_text, state, snap.source, snap.captured_at)


def _limits_footer(rows: list[LimitRow], now: datetime) -> str:
    """Names the source and age of the oldest row with data, so no row looks newer than it is."""
    captured = [r for r in rows if r.state != "empty" and r.captured_at is not None]
    if not captured:
        return "No limit data yet"
    oldest = min(captured, key=lambda r: r.captured_at)
    return f"Limits from {_SOURCE_NAMES[oldest.source]} · {format_age((now - oldest.captured_at).total_seconds())}"


def _backup_error(status: store.ApiStatus, rows: list[LimitRow], now: datetime, cfg: Config) -> str | None:
    """The last backup failure, while it still matters.

    Shown only when the backup is on, no success has happened since the failure, and either a core
    row is stale or empty (the backup is needed) or the failure is recent. An old failure would
    otherwise linger while fresh status line data makes polling unnecessary.
    """
    if not cfg.backup_source or not status.last_error or status.last_attempt is None:
        return None
    if status.last_success is not None and status.last_attempt <= status.last_success:
        return None
    needed = any(r.state in ("stale", "empty") for r in rows if r.key in _ALWAYS_SHOWN)
    recent = (now - status.last_attempt).total_seconds() < cfg.stale_after_s
    return status.last_error if needed or recent else None


def current_limits(snaps: dict[str, LimitSnapshot], last_poll: LastPoll | None) -> dict[str, LimitSnapshot]:
    """Drop per-model windows that the last successful backup poll no longer returned.

    The endpoint sends a null for a per-model window that has gone away, and nothing is saved for it,
    so its last snapshot would otherwise be shown (and drive model polling) forever. The decision uses
    the set of windows the poll returned, not snapshot times: a repeat of the previous values within a
    minute is not saved, so a returned window's newest snapshot can be older than the poll. A snapshot
    newer than the poll (from the status line) is kept. The core windows always stay, and before the
    first successful poll since start (``last_poll`` None) nothing is dropped.
    """
    if last_poll is None:
        return snaps
    return {
        k: s for k, s in snaps.items() if k in _ALWAYS_SHOWN or k in last_poll.windows or s.captured_at > last_poll.at
    }


def build_view(
    conn: sqlite3.Connection,
    now: datetime,
    cfg: Config,
    plan: str | None,
    range_days: int = 30,
    last_ingest: datetime | None = None,
    tz: tzinfo | None = None,
    last_poll: LastPoll | None = None,
) -> WidgetView:
    """Read the database and describe the widget as of ``now`` (tz-aware).

    ``last_poll`` is the last successful backup poll since start, if any (see ``current_limits``).
    """
    status = store.get_api_status(conn)
    snaps = current_limits(store.latest_limits(conn), last_poll)
    keys = [*_ALWAYS_SHOWN, *sorted(snaps.keys() - set(_ALWAYS_SHOWN))]
    rows = [_limit_row(key, snaps.get(key), now, cfg, tz) for key in keys]

    # The tiles need a month of days even when the chart shows less.
    today = now.astimezone(tz).date()
    span = max(range_days, _MONTH_DAYS)
    days = store.daily_tokens(conn, today - timedelta(days=span - 1), today, tz)
    totals = [sum(d.by_family.values()) for d in days]

    if last_ingest is None:
        footer_tokens = "Tokens · not read yet"
    else:
        footer_tokens = f"Tokens · {format_age((now - last_ingest).total_seconds())}"

    return WidgetView(
        plan=plan,
        limits=rows,
        tiles=Tiles(today=totals[-1], week=sum(totals[-_WEEK_DAYS:]), month=sum(totals[-_MONTH_DAYS:])),
        days=days[-range_days:],
        footer_limits=_limits_footer(rows, now),
        footer_tokens=footer_tokens,
        backup_error=_backup_error(status, rows, now, cfg),
        stale=any(r.state == "stale" for r in rows),
    )
