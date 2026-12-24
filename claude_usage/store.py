"""The SQLite store: connection setup, migrations and every SQL statement in the project.

Timestamps are stored as UTC ISO-8601 text. Connections are in autocommit mode; each write
function wraps its statements in one ``BEGIN IMMEDIATE`` transaction.
"""

import sqlite3
import time
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta, tzinfo
from datetime import time as day_time
from typing import TYPE_CHECKING

from claude_usage import paths
from claude_usage.models import FAMILIES, DailyTokens, LimitSnapshot, MessageUsage, model_family

if TYPE_CHECKING:
    from collections.abc import Iterable, Iterator
    from pathlib import Path

# MIGRATIONS[n] takes the file from user_version n to n + 1. Statements are split on ";".
MIGRATIONS = [
    """
    CREATE TABLE limit_snapshot (
      id INTEGER PRIMARY KEY,
      captured_at TEXT NOT NULL,
      source TEXT NOT NULL,
      window TEXT NOT NULL,
      used_pct REAL NOT NULL,
      resets_at TEXT
    );
    CREATE INDEX limit_snapshot_window_time ON limit_snapshot(window, captured_at);
    CREATE TABLE message_usage (
      message_id TEXT NOT NULL,
      request_id TEXT NOT NULL,
      ts TEXT NOT NULL,
      model TEXT NOT NULL,
      project TEXT NOT NULL,
      input_tokens INTEGER, output_tokens INTEGER,
      cache_read_tokens INTEGER, cache_write_tokens INTEGER,
      PRIMARY KEY (message_id, request_id)
    );
    CREATE TABLE daily_backfill (
      day TEXT NOT NULL, model TEXT NOT NULL, tokens INTEGER NOT NULL,
      PRIMARY KEY (day, model)
    );
    CREATE TABLE ingest_file (
      path TEXT PRIMARY KEY, size INTEGER, mtime REAL, offset INTEGER
    );
    CREATE TABLE api_status (
      id INTEGER PRIMARY KEY CHECK (id = 1),
      last_attempt TEXT, last_success TEXT, last_error TEXT
    )
    """,
    # Version 2: daily_tokens filters messages by time on every redraw.
    "CREATE INDEX message_usage_ts ON message_usage(ts)",
]
SCHEMA_VERSION = len(MIGRATIONS)

_TOKEN_TYPES = ("input", "output", "cache_read", "cache_write")


@dataclass(frozen=True, slots=True)
class IngestState:
    """How far one session log has been read."""

    path: str
    size: int
    mtime: float
    offset: int


@dataclass(frozen=True, slots=True)
class ApiStatus:
    """Health of the backup source. Datetimes are tz-aware UTC."""

    last_attempt: datetime | None
    last_success: datetime | None
    last_error: str | None


def connect(path: Path | None = None, busy_timeout_ms: int = 5000) -> sqlite3.Connection:
    """Open the database, creating or migrating it as needed."""
    conn = sqlite3.connect(path or paths.db_path(), timeout=busy_timeout_ms / 1000, isolation_level=None)
    try:
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        _enable_wal(conn, busy_timeout_ms)
        _migrate(conn)
    except BaseException:
        conn.close()
        raise
    return conn


def _enable_wal(conn: sqlite3.Connection, busy_timeout_ms: int) -> None:
    # Switching a new file to WAL fails at once, ignoring the busy timeout, if another connection
    # is doing the same (the widget and status line can both be first). So retry here.
    deadline = time.monotonic() + busy_timeout_ms / 1000
    while True:
        try:
            conn.execute("PRAGMA journal_mode = WAL")
            return
        except sqlite3.OperationalError:
            if time.monotonic() >= deadline:
                raise
            time.sleep(0.01)


def _user_version(conn: sqlite3.Connection) -> int:
    return conn.execute("PRAGMA user_version").fetchone()[0]


def _migrate(conn: sqlite3.Connection) -> None:
    # Checked without a lock first, so opening an up-to-date file never waits on a writer.
    if _user_version(conn) >= SCHEMA_VERSION:
        return
    with _transaction(conn):
        # Read again under the lock: another process may have migrated in the meantime.
        for version in range(_user_version(conn), SCHEMA_VERSION):
            for statement in MIGRATIONS[version].split(";"):
                conn.execute(statement)
            conn.execute(f"PRAGMA user_version = {version + 1}")


@contextmanager
def _transaction(conn: sqlite3.Connection) -> Iterator[None]:
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield
        conn.commit()
    except BaseException:
        conn.rollback()
        raise


def _to_text(dt: datetime) -> str:
    if dt.utcoffset() is None:
        raise ValueError(f"naive datetime not allowed: {dt!r}")
    return dt.astimezone(UTC).isoformat()


def _from_text(text: str | None) -> datetime | None:
    return None if text is None else datetime.fromisoformat(text)


def save_limit_snapshots(conn: sqlite3.Connection, snaps: list[LimitSnapshot], dedupe_s: int = 60) -> int:
    """Insert snapshots, skipping repeats of the latest row for the same window and source.

    A repeat has equal ``used_pct`` and ``resets_at`` and follows that row by less than ``dedupe_s``
    seconds. Returns the number of rows written.
    """
    written = 0
    with _transaction(conn):
        for s in snaps:
            captured = _to_text(s.captured_at)
            resets = None if s.resets_at is None else _to_text(s.resets_at)
            last = conn.execute(
                "SELECT captured_at, used_pct, resets_at FROM limit_snapshot"
                " WHERE window = ? AND source = ? ORDER BY captured_at DESC, id DESC LIMIT 1",
                (s.window, s.source),
            ).fetchone()
            if (
                last is not None
                and last["used_pct"] == s.used_pct
                and last["resets_at"] == resets
                and s.captured_at - datetime.fromisoformat(last["captured_at"]) < timedelta(seconds=dedupe_s)
            ):
                continue
            conn.execute(
                "INSERT INTO limit_snapshot (captured_at, source, window, used_pct, resets_at) VALUES (?, ?, ?, ?, ?)",
                (captured, s.source, s.window, s.used_pct, resets),
            )
            written += 1
    return written


def latest_limits(conn: sqlite3.Connection) -> dict[str, LimitSnapshot]:
    """The newest snapshot of each window, whichever source it came from."""
    rows = conn.execute(
        "SELECT s.* FROM (SELECT DISTINCT window FROM limit_snapshot) AS w"
        " JOIN limit_snapshot AS s ON s.id = ("
        "SELECT id FROM limit_snapshot WHERE window = w.window ORDER BY captured_at DESC, id DESC LIMIT 1)"
    )
    return {
        r["window"]: LimitSnapshot(
            r["window"], r["used_pct"], _from_text(r["resets_at"]), _from_text(r["captured_at"]), r["source"]
        )
        for r in rows
    }


def latest_capture(conn: sqlite3.Connection, source: str) -> datetime | None:
    """When ``source`` last had a snapshot saved."""
    row = conn.execute("SELECT MAX(captured_at) FROM limit_snapshot WHERE source = ?", (source,)).fetchone()
    return _from_text(row[0])


def upsert_messages(conn: sqlite3.Connection, rows: Iterable[MessageUsage]) -> int:
    """Insert or replace messages by ``(message_id, request_id)``. Returns the number of rows processed."""
    # Built before the transaction so the write lock is not held while the caller parses logs.
    values = [
        (
            m.message_id,
            m.request_id,
            _to_text(m.ts),
            m.model,
            m.project,
            m.input_tokens,
            m.output_tokens,
            m.cache_read_tokens,
            m.cache_write_tokens,
        )
        for m in rows
    ]
    with _transaction(conn):
        conn.executemany("INSERT OR REPLACE INTO message_usage VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", values)
    return len(values)


def get_ingest_state(conn: sqlite3.Connection, path: str) -> IngestState | None:
    row = conn.execute("SELECT path, size, mtime, offset FROM ingest_file WHERE path = ?", (path,)).fetchone()
    return None if row is None else IngestState(*row)


def set_ingest_state(conn: sqlite3.Connection, st: IngestState) -> None:
    with _transaction(conn):
        conn.execute("INSERT OR REPLACE INTO ingest_file VALUES (?, ?, ?, ?)", (st.path, st.size, st.mtime, st.offset))


def upsert_backfill(conn: sqlite3.Connection, rows: dict[tuple[date, str], int]) -> None:
    """Insert or replace backfill rows. Keys are ``(day, model id)``.

    Rows missing from ``rows`` are kept: ``stats-cache.json`` drops old days, and their history must stay.
    """
    with _transaction(conn):
        conn.executemany(
            "INSERT OR REPLACE INTO daily_backfill VALUES (?, ?, ?)",
            [(day.isoformat(), model, tokens) for (day, model), tokens in rows.items()],
        )


def daily_tokens(conn: sqlite3.Connection, start: date, end: date, tz: tzinfo | None = None) -> list[DailyTokens]:
    """One entry per local day from ``start`` to ``end`` inclusive.

    ``tz`` defaults to the system's local zone. Days with no messages fall back to backfill.
    """
    days = [start + timedelta(days=i) for i in range((end - start).days + 1)]

    # One extra day each side covers every UTC offset; rows outside the range are dropped below.
    lower = datetime.combine(start - timedelta(days=1), day_time(), UTC)
    upper = datetime.combine(end + timedelta(days=2), day_time(), UTC)
    from_messages: dict[date, tuple[dict[str, int], dict[str, int]]] = {}
    for r in conn.execute(
        "SELECT ts, model, input_tokens, output_tokens, cache_read_tokens, cache_write_tokens"
        " FROM message_usage WHERE ts >= ? AND ts < ?",
        (_to_text(lower), _to_text(upper)),
    ):
        day = datetime.fromisoformat(r["ts"]).astimezone(tz).date()
        by_family, by_type = from_messages.setdefault(day, (dict.fromkeys(FAMILIES, 0), dict.fromkeys(_TOKEN_TYPES, 0)))
        for kind in _TOKEN_TYPES:
            tokens = r[f"{kind}_tokens"] or 0
            by_type[kind] += tokens
            by_family[model_family(r["model"])] += tokens

    from_backfill: dict[date, dict[str, int]] = {}
    for r in conn.execute(
        "SELECT day, model, tokens FROM daily_backfill WHERE day BETWEEN ? AND ?",
        (start.isoformat(), end.isoformat()),
    ):
        by_family = from_backfill.setdefault(date.fromisoformat(r["day"]), dict.fromkeys(FAMILIES, 0))
        by_family[model_family(r["model"])] += r["tokens"]

    result = []
    for day in days:
        if day in from_messages:
            result.append(DailyTokens(day, *from_messages[day]))
        elif day in from_backfill:
            result.append(DailyTokens(day, from_backfill[day], None))
        else:
            result.append(DailyTokens(day, dict.fromkeys(FAMILIES, 0), dict.fromkeys(_TOKEN_TYPES, 0)))
    return result


def record_api_status(conn: sqlite3.Connection, at: datetime, error: str | None) -> None:
    """Record one backup-source attempt. ``error`` None means success; a failure keeps ``last_success``."""
    attempt = _to_text(at)
    with _transaction(conn):
        conn.execute(
            "INSERT INTO api_status (id, last_attempt, last_success, last_error) VALUES (1, ?, ?, ?)"
            " ON CONFLICT (id) DO UPDATE SET last_attempt = excluded.last_attempt,"
            " last_success = COALESCE(excluded.last_success, last_success), last_error = excluded.last_error",
            (attempt, attempt if error is None else None, error),
        )


def get_api_status(conn: sqlite3.Connection) -> ApiStatus:
    row = conn.execute("SELECT last_attempt, last_success, last_error FROM api_status WHERE id = 1").fetchone()
    if row is None:
        return ApiStatus(None, None, None)
    return ApiStatus(_from_text(row["last_attempt"]), _from_text(row["last_success"]), row["last_error"])
