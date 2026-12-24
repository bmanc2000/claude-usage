"""Tests for the SQLite store."""

import sqlite3
import threading
import time
from contextlib import closing
from datetime import UTC, date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest

from claude_usage.models import FAMILIES, LimitSnapshot, MessageUsage
from claude_usage.store import (
    SCHEMA_VERSION,
    ApiStatus,
    IngestState,
    connect,
    daily_tokens,
    get_api_status,
    get_ingest_state,
    latest_capture,
    latest_limits,
    record_api_status,
    save_limit_snapshots,
    set_ingest_state,
    upsert_backfill,
    upsert_messages,
)

T0 = datetime(2026, 12, 23, 12, 0, tzinfo=UTC)
NAIVE = datetime(2026, 12, 23, 12, 0)  # noqa: DTZ001  naive on purpose: the store must reject it
LA = ZoneInfo("America/Los_Angeles")
ZERO_TYPES = {"input": 0, "output": 0, "cache_read": 0, "cache_write": 0}


@pytest.fixture
def conn(tmp_path):
    with closing(connect(tmp_path / "u.db")) as c:
        yield c


def snap(at=T0, pct=10.0, window="five_hour", source="statusline", resets_at=None):
    return LimitSnapshot(window, pct, resets_at, at, source)


def msg(mid="m1", rid="r1", ts=T0, model="claude-opus-5-5", tokens=(1, 2, 3, 4)):
    return MessageUsage(mid, rid, ts, model, "proj", *tokens)


def count(conn, table):
    return conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]


def test_connect_creates_schema_and_wal(conn):
    assert conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
    assert conn.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION == 2
    assert conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1
    assert conn.execute("PRAGMA busy_timeout").fetchone()[0] == 5000
    assert conn.row_factory is sqlite3.Row
    names = {r["name"] for r in conn.execute("SELECT name FROM sqlite_master")}
    expected = {"limit_snapshot", "limit_snapshot_window_time", "message_usage", "message_usage_ts", "daily_backfill"}
    assert expected | {"ingest_file", "api_status"} <= names


def test_v1_database_migrates_to_v2(tmp_path):
    from claude_usage import store

    path = tmp_path / "v1.db"
    with closing(sqlite3.connect(path, isolation_level=None)) as raw:
        for statement in store.MIGRATIONS[0].split(";"):
            raw.execute(statement)
        raw.execute("PRAGMA user_version = 1")
        raw.execute(
            "INSERT INTO message_usage VALUES ('m', 'r', ?, 'claude-opus-5-5', 'p', 1, 2, 3, 4)", (T0.isoformat(),)
        )
    with closing(connect(path)) as c:
        assert c.execute("PRAGMA user_version").fetchone()[0] == 2
        index = c.execute("SELECT sql FROM sqlite_master WHERE name = 'message_usage_ts'").fetchone()
        assert index is not None and "message_usage(ts)" in index[0].replace(" ", "")
        assert count(c, "message_usage") == 1


def test_connect_defaults_to_data_dir(tmp_home):
    with closing(connect()):
        pass
    assert (tmp_home / "usage.db").is_file()


def test_connect_twice_is_idempotent(tmp_path):
    with closing(connect(tmp_path / "u.db")) as first:
        save_limit_snapshots(first, [snap()])
    with closing(connect(tmp_path / "u.db")) as second:
        assert second.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION
        assert count(second, "limit_snapshot") == 1


def test_connect_from_many_openers_at_once(tmp_path):
    errors = []

    def opener(path, barrier):
        barrier.wait()
        try:
            connect(path).close()
        except Exception as exc:
            errors.append(exc)

    for i in range(20):
        barrier = threading.Barrier(8)
        threads = [threading.Thread(target=opener, args=(tmp_path / f"{i}.db", barrier)) for _ in range(8)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
    assert errors == []


@pytest.mark.parametrize(
    ("second", "rows"),
    [
        (snap(T0 + timedelta(seconds=30)), 1),
        (snap(T0 + timedelta(seconds=90)), 2),
        (snap(T0 + timedelta(seconds=10), pct=11.0), 2),
        (snap(T0 + timedelta(seconds=10), resets_at=T0 + timedelta(hours=1)), 2),
        (snap(T0 + timedelta(seconds=10), source="api"), 2),
        (snap(T0 + timedelta(seconds=10), window="seven_day"), 2),
    ],
)
def test_snapshot_dedupe(conn, second, rows):
    assert save_limit_snapshots(conn, [snap()]) == 1
    assert save_limit_snapshots(conn, [second]) == rows - 1
    assert count(conn, "limit_snapshot") == rows


def test_snapshot_dedupe_compares_with_same_source(conn):
    save_limit_snapshots(conn, [snap(), snap(T0 + timedelta(seconds=5), pct=50.0, source="api")])
    assert save_limit_snapshots(conn, [snap(T0 + timedelta(seconds=10))]) == 0


def test_latest_limits_newest_across_sources(conn):
    reset = T0 + timedelta(hours=5)
    newer = snap(T0 + timedelta(seconds=1), pct=20.0, source="api", resets_at=reset)
    weekly = snap(window="seven_day", pct=30.0)
    save_limit_snapshots(conn, [snap(), newer, weekly])
    assert latest_limits(conn) == {"five_hour": newer, "seven_day": weekly}


def test_latest_capture(conn):
    assert latest_capture(conn, "statusline") is None
    save_limit_snapshots(conn, [snap(), snap(T0 + timedelta(microseconds=5), pct=11.0)])
    assert latest_capture(conn, "statusline") == T0 + timedelta(microseconds=5)
    assert latest_capture(conn, "api") is None


def test_timestamps_stored_as_utc(conn):
    local = T0.astimezone(timezone(timedelta(hours=-8)))
    save_limit_snapshots(conn, [snap(local, resets_at=local)])
    row = conn.execute("SELECT captured_at, resets_at FROM limit_snapshot").fetchone()
    assert tuple(row) == (T0.isoformat(), T0.isoformat())


@pytest.mark.parametrize(
    "write",
    [
        lambda c: save_limit_snapshots(c, [snap(), snap(NAIVE, window="seven_day")]),
        lambda c: save_limit_snapshots(c, [snap(resets_at=NAIVE)]),
        lambda c: upsert_messages(c, [msg(), msg(mid="m2", ts=NAIVE)]),
        lambda c: record_api_status(c, NAIVE, None),
    ],
)
def test_naive_datetimes_rejected_without_partial_writes(conn, write):
    with pytest.raises(ValueError):
        write(conn)
    assert not conn.in_transaction
    for table in ("limit_snapshot", "message_usage", "api_status"):
        assert count(conn, table) == 0


def test_upsert_last_copy_wins(conn):
    assert upsert_messages(conn, [msg(tokens=(1, 5, 0, 0))]) == 1
    assert upsert_messages(conn, iter([msg(tokens=(1, 9, 0, 0))])) == 1
    assert count(conn, "message_usage") == 1
    assert conn.execute("SELECT output_tokens FROM message_usage").fetchone()[0] == 9


def test_ingest_state_roundtrip(conn):
    assert get_ingest_state(conn, "a.jsonl") is None
    set_ingest_state(conn, IngestState("a.jsonl", 10, 1.5, 8))
    set_ingest_state(conn, IngestState("a.jsonl", 20, 2.5, 20))
    assert get_ingest_state(conn, "a.jsonl") == IngestState("a.jsonl", 20, 2.5, 20)


def test_daily_tokens_local_day_buckets(conn):
    upsert_messages(
        conn,
        [
            msg(mid="a", ts=datetime(2026, 12, 23, 7, 59, tzinfo=UTC)),
            msg(mid="b", ts=datetime(2026, 12, 23, 8, 1, tzinfo=UTC), model="claude-haiku-4-5"),
        ],
    )
    first, second = daily_tokens(conn, date(2026, 12, 22), date(2026, 12, 23), tz=LA)
    assert first.day == date(2026, 12, 22)
    assert first.by_family == dict.fromkeys(FAMILIES, 0) | {"Opus": 10}
    assert first.by_type == {"input": 1, "output": 2, "cache_read": 3, "cache_write": 4}
    assert second.day == date(2026, 12, 23)
    assert second.by_family == dict.fromkeys(FAMILIES, 0) | {"Haiku": 10}


def test_daily_tokens_backfill_only_for_empty_days(conn):
    d1, d2 = date(2026, 12, 1), date(2026, 12, 2)
    upsert_backfill(conn, {(d1, "claude-sonnet-5-6"): 100, (d1, "claude-sonnet-4"): 1, (d2, "claude-opus-5-5"): 999})
    upsert_messages(conn, [msg(ts=datetime(2026, 12, 2, 12, tzinfo=UTC))])
    first, second = daily_tokens(conn, d1, d2, tz=UTC)
    assert first.by_family == dict.fromkeys(FAMILIES, 0) | {"Sonnet": 101}
    assert first.by_type is None
    assert second.by_family == dict.fromkeys(FAMILIES, 0) | {"Opus": 10}
    assert second.by_type is not None


def test_upsert_backfill_keeps_days_missing_from_later_loads(conn):
    d1, d2 = date(2026, 12, 1), date(2026, 12, 2)
    upsert_backfill(conn, {(d1, "claude-opus-5-5"): 5, (d2, "claude-opus-5-5"): 6})
    upsert_backfill(conn, {(d2, "claude-opus-5-5"): 7})
    first, second = daily_tokens(conn, d1, d2, tz=UTC)
    assert (first.by_family["Opus"], second.by_family["Opus"]) == (5, 7)


def test_daily_tokens_zero_fills_range(conn):
    d = date(2026, 12, 1)
    days = daily_tokens(conn, d, d + timedelta(days=6))
    assert [x.day for x in days] == [d + timedelta(days=i) for i in range(7)]
    assert all(x.by_family == dict.fromkeys(FAMILIES, 0) and x.by_type == ZERO_TYPES for x in days)


def test_api_status_roundtrip(conn):
    assert get_api_status(conn) == ApiStatus(None, None, None)
    record_api_status(conn, T0, None)
    assert get_api_status(conn) == ApiStatus(T0, T0, None)
    later = T0 + timedelta(minutes=5)
    record_api_status(conn, later, "offline")
    assert get_api_status(conn) == ApiStatus(later, T0, "offline")
    record_api_status(conn, later, None)
    assert get_api_status(conn) == ApiStatus(later, later, None)


def test_writer_waits_for_lock_then_gives_up(tmp_path):
    path = tmp_path / "u.db"
    with closing(connect(path)) as holder, closing(connect(path, busy_timeout_ms=200)) as waiter:
        holder.execute("BEGIN IMMEDIATE")
        start = time.monotonic()
        with pytest.raises(sqlite3.OperationalError):
            save_limit_snapshots(waiter, [snap()])
        assert 0.1 < time.monotonic() - start < 2
        assert not waiter.in_transaction
        holder.rollback()
        assert save_limit_snapshots(waiter, [snap()]) == 1
