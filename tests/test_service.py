"""Tests for the background service. Nothing here touches the real profile or the network."""

import logging
import sqlite3
import threading
import time
from contextlib import closing
from datetime import UTC, datetime, timedelta

import pytest

from claude_usage import ingest, limits_api, store
from claude_usage.config import Config
from claude_usage.models import LimitSnapshot
from claude_usage.service import UsageService, should_poll_backup
from claude_usage.view_model import LastPoll

NOW = datetime(2026, 1, 15, 12, 0, tzinfo=UTC)


def _ago(seconds):
    return None if seconds is None else NOW - timedelta(seconds=seconds)


@pytest.fixture
def make_service(qtbot, tmp_home, claude_dir):
    """Build services that are always stopped before the environment is restored."""
    services = []

    def make(cfg=None, **kwargs):
        kwargs.setdefault("poll_fn", lambda conn, cred_path, now: [])
        service = UsageService(cfg or Config(), **kwargs)
        services.append(service)
        return service

    yield make
    for service in services:
        service.stop()


def _idle(qtbot, service):
    qtbot.waitUntil(lambda: not service._in_flight, timeout=5000)


@pytest.mark.parametrize(
    "five_hour,seven_day,since_try,model,expected",
    [
        (None, None, None, False, True),
        (300, 300, None, False, False),
        (700, 700, 100, False, False),
        (700, 700, 301, False, True),
        (60, 60, 901, True, True),
        (60, 60, 899, True, False),
        # One core window going stale is enough, whatever the other one's age.
        (3 * 3600, 20, None, False, True),
        (20, None, None, False, True),
        (3 * 3600, 20, 100, False, False),
    ],
)
def test_should_poll_backup(five_hour, seven_day, since_try, model, expected):
    captures = {"five_hour": _ago(five_hour), "seven_day": _ago(seven_day)}
    assert should_poll_backup(NOW, captures, _ago(since_try), model, Config()) is expected


def test_backup_disabled():
    assert not should_poll_backup(NOW, {"five_hour": None, "seven_day": None}, None, True, Config(backup_source=False))


def test_stale_core_window_polls_backup_despite_fresh_status_line(qtbot, make_service):
    """The 5-hour row from the backup is 3 h old; the status line only reports the weekly window."""
    with closing(store.connect()) as conn:
        store.save_limit_snapshots(
            conn,
            [
                LimitSnapshot("five_hour", 10.0, None, NOW - timedelta(hours=3), "api"),
                LimitSnapshot("seven_day", 20.0, None, NOW - timedelta(seconds=20), "statusline"),
            ],
        )
        store.record_api_status(conn, NOW - timedelta(hours=3), None)
    calls = []
    service = make_service(poll_fn=lambda conn, cred_path, now: calls.append(now), clock=lambda: NOW)
    service._check_backup()
    _idle(qtbot, service)
    assert calls == [NOW]


CORE = ("five_hour", "seven_day")


def _seed_model_row():
    with closing(store.connect()) as conn:
        store.save_limit_snapshots(
            conn,
            [
                LimitSnapshot("seven_day_opus", 5.0, None, NOW - timedelta(hours=1), "api"),
                *(LimitSnapshot(w, 10.0, None, NOW - timedelta(seconds=20), "statusline") for w in CORE),
            ],
        )
        store.record_api_status(conn, NOW - timedelta(hours=1), None)


def test_model_rows_the_last_successful_poll_did_not_return_do_not_drive_polling(qtbot, make_service):
    """Core windows are fresh; a per-model row the endpoint no longer returns must not keep polling."""
    _seed_model_row()
    calls = []
    service = make_service(poll_fn=lambda conn, cred_path, now: calls.append(now), clock=lambda: NOW)
    service._last_poll = LastPoll(NOW - timedelta(hours=1), frozenset(CORE))
    service._check_backup()
    _idle(qtbot, service)
    assert calls == []


def test_model_rows_the_last_successful_poll_returned_drive_polling(qtbot, make_service):
    _seed_model_row()
    calls = []
    service = make_service(poll_fn=lambda conn, cred_path, now: calls.append(now), clock=lambda: NOW)
    service._last_poll = LastPoll(NOW - timedelta(hours=1), frozenset({*CORE, "seven_day_opus"}))
    service._check_backup()
    _idle(qtbot, service)
    assert calls == [NOW]


def test_model_rows_drive_polling_before_any_successful_poll(qtbot, make_service):
    _seed_model_row()
    calls = []
    service = make_service(poll_fn=lambda conn, cred_path, now: calls.append(now), clock=lambda: NOW)
    service._check_backup()
    _idle(qtbot, service)
    assert calls == [NOW]


def test_start_checks_backup_at_once(qtbot, make_service):
    calls = []
    service = make_service(poll_fn=lambda conn, cred_path, now: calls.append(now), clock=lambda: NOW)
    service.start()
    _idle(qtbot, service)
    assert calls == [NOW]


def test_service_emits_view_on_start(qtbot, make_service):
    service = make_service(Config(backup_source=False))
    with qtbot.waitSignal(service.view_changed, timeout=5000):
        service.start()


def test_refresh_does_not_block_ui(qtbot, make_service):
    started = threading.Event()

    def slow_poll(conn, cred_path, now):
        started.set()
        time.sleep(2)
        return []

    service = make_service(poll_fn=slow_poll)
    before = time.perf_counter()
    service.refresh()
    assert time.perf_counter() - before < 0.1
    assert started.wait(5)


def test_failed_job_does_not_stop_later_jobs(qtbot, make_service):
    calls = []

    def locked_once(conn, projects_dir):
        calls.append(1)
        if len(calls) == 1:
            raise sqlite3.OperationalError("database is locked")
        return 0

    service = make_service(Config(backup_source=False), ingest_fn=locked_once, clock=lambda: NOW)
    with qtbot.waitSignal(service.view_changed, timeout=5000) as first:
        service.refresh()
    assert first.args[0].footer_tokens == "Tokens · not read yet"
    _idle(qtbot, service)
    with qtbot.waitSignal(service.view_changed, timeout=5000) as second:
        service.refresh()
    assert len(calls) == 2
    assert second.args[0].footer_tokens == "Tokens · just now"


def test_job_of_same_kind_is_skipped_while_in_flight(qtbot, make_service):
    release = threading.Event()
    calls = []

    def blocked(conn, projects_dir):
        calls.append(1)
        release.wait(5)
        return 0

    service = make_service(Config(backup_source=False), ingest_fn=blocked)
    service.refresh()
    service.refresh()
    release.set()
    _idle(qtbot, service)
    assert len(calls) == 1


def test_refresh_forces_backup_even_with_fresh_status_line(qtbot, make_service):
    with closing(store.connect()) as conn:
        store.save_limit_snapshots(
            conn,
            [LimitSnapshot(w, 10.0, None, NOW, "statusline") for w in ("five_hour", "seven_day")],
        )
    calls = []
    service = make_service(poll_fn=lambda conn, cred_path, now: calls.append(now), clock=lambda: NOW)
    service._check_backup()
    _idle(qtbot, service)
    assert calls == []
    service.refresh()
    _idle(qtbot, service)
    assert calls == [NOW]


def test_refresh_skips_backup_when_disabled(qtbot, make_service):
    calls = []
    service = make_service(Config(backup_source=False), poll_fn=lambda *args: calls.append(1))
    service.refresh()
    _idle(qtbot, service)
    assert calls == []


def test_failed_backup_is_not_retried_before_its_interval(qtbot, make_service):
    now = [NOW]
    calls = []

    def broken(conn, cred_path, at):
        calls.append(at)
        raise OverflowError("boom")

    service = make_service(poll_fn=broken, clock=lambda: now[0])
    service._check_backup()
    _idle(qtbot, service)
    now[0] = NOW + timedelta(seconds=60)
    service._check_backup()
    _idle(qtbot, service)
    assert calls == [NOW]
    now[0] = NOW + timedelta(seconds=300)
    service._check_backup()
    _idle(qtbot, service)
    assert len(calls) == 2


def test_backup_failure_logs_only_the_exception_class(qtbot, make_service, caplog):
    def leaky(conn, cred_path, now):
        raise RuntimeError("secret-token")

    service = make_service(poll_fn=leaky)
    with caplog.at_level(logging.DEBUG):
        service.refresh()
        _idle(qtbot, service)
    assert "RuntimeError" in caplog.text
    assert "secret-token" not in caplog.text


def test_set_range_rebuilds(qtbot, make_service):
    service = make_service(Config(backup_source=False))
    for days in (7, 90):
        with qtbot.waitSignal(service.view_changed, timeout=5000) as signal:
            service.set_range(days)
        assert len(signal.args[0].days) == days


def test_start_runs_backfill_once_and_reads_plan(qtbot, make_service, claude_dir, monkeypatch):
    (claude_dir / ".credentials.json").write_text('{"claudeAiOauth": {"subscriptionType": "max"}}', encoding="utf-8")
    calls = []
    monkeypatch.setattr(ingest, "load_backfill", lambda conn, stats_cache: calls.append(stats_cache) or 0)
    service = make_service(Config(backup_source=False))
    with qtbot.waitSignal(service.view_changed, timeout=5000) as signal:
        service.start()
    assert signal.args[0].plan == "Max plan"
    _idle(qtbot, service)
    assert calls == [claude_dir / "stats-cache.json"]


def test_stop_silences_pending_results(qtbot, make_service):
    service = make_service(Config(backup_source=False))
    service.start()
    service.stop()
    emitted = []
    service.view_changed.connect(emitted.append)
    _idle(qtbot, service)
    assert emitted == []
    assert not any(timer.isActive() for timer in service._timers)


def test_three_failed_rebuilds_in_a_row_report_refresh_failure(qtbot, make_service, monkeypatch):
    from claude_usage import service as service_module
    from claude_usage.view_model import REFRESH_FAILED_TEXT

    real_build = service_module.build_view

    def broken(*args, **kwargs):
        raise sqlite3.DatabaseError("file is not a database")

    service = make_service(Config(backup_source=False))
    failures = []
    service.refresh_failed.connect(failures.append)
    monkeypatch.setattr(service_module, "build_view", broken)
    service.set_range(7)
    service.set_range(30)
    assert failures == []
    service.set_range(90)
    assert failures == [REFRESH_FAILED_TEXT]

    # A success resets the count: two more failures stay quiet.
    monkeypatch.setattr(service_module, "build_view", real_build)
    with qtbot.waitSignal(service.view_changed, timeout=5000):
        service.set_range(7)
    monkeypatch.setattr(service_module, "build_view", broken)
    service.set_range(30)
    service.set_range(90)
    assert failures == [REFRESH_FAILED_TEXT]


_PAYLOAD = {
    "five_hour": {"utilization": 10.0, "resets_at": "2026-01-15T15:00:00+00:00"},
    "seven_day": {"utilization": 20.0, "resets_at": "2026-01-20T15:00:00+00:00"},
    "seven_day_opus": {"utilization": 30.0, "resets_at": "2026-01-20T15:00:00+00:00"},
}


def _polling_service(make_service, monkeypatch, now, payloads):
    """A service whose backup goes through the real ``limits_api.poll`` with a fake fetch and token."""
    monkeypatch.setattr(limits_api, "read_token", lambda path, at: "token")

    def poll(conn, cred_path, at):
        return limits_api.poll(conn, cred_path, at, fetch=lambda token: payloads[0])

    service = make_service(poll_fn=poll, clock=lambda: now[0])
    views = []
    service.view_changed.connect(views.append)
    return service, views


def _backup_now(qtbot, service):
    service._start_backup()
    _idle(qtbot, service)


def test_model_row_survives_two_identical_polls_close_together(qtbot, make_service, monkeypatch):
    """The second poll's snapshots repeat the first's within 60 s, so they aren't saved; the row must stay."""
    now = [NOW]
    service, views = _polling_service(make_service, monkeypatch, now, [_PAYLOAD])
    _backup_now(qtbot, service)
    now[0] = NOW + timedelta(seconds=30)
    _backup_now(qtbot, service)
    assert [r.key for r in views[-1].limits] == ["five_hour", "seven_day", "seven_day_opus"]
    with closing(store.connect()) as conn:
        snaps = store.latest_limits(conn)
    assert snaps["seven_day_opus"].captured_at == NOW  # the second copy really was skipped


def test_model_row_the_endpoint_stops_returning_is_hidden(qtbot, make_service, monkeypatch):
    now = [NOW]
    payloads = [_PAYLOAD]
    service, views = _polling_service(make_service, monkeypatch, now, payloads)
    _backup_now(qtbot, service)
    assert "seven_day_opus" in [r.key for r in views[-1].limits]
    payloads[0] = {**_PAYLOAD, "seven_day_opus": None}
    now[0] = NOW + timedelta(minutes=15)
    _backup_now(qtbot, service)
    assert [r.key for r in views[-1].limits] == ["five_hour", "seven_day"]


def test_failed_poll_keeps_model_rows_from_the_last_success(qtbot, make_service, monkeypatch):
    now = [NOW]
    payloads = [_PAYLOAD]
    service, views = _polling_service(make_service, monkeypatch, now, payloads)
    _backup_now(qtbot, service)
    payloads[0] = {"unexpected": True}
    now[0] = NOW + timedelta(minutes=15)
    _backup_now(qtbot, service)
    assert "seven_day_opus" in [r.key for r in views[-1].limits]
