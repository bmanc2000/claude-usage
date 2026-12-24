"""Tests for the view model: database state plus the current time to what the UI shows."""

from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from claude_usage import store
from claude_usage.config import Config
from claude_usage.models import LimitSnapshot, MessageUsage
from claude_usage.view_model import (
    LastPoll,
    Tiles,
    bar_color,
    build_view,
    format_age,
    format_reset,
    format_tokens,
    window_label,
)

TZ = ZoneInfo("America/Los_Angeles")
NOW = datetime(2026, 12, 23, 9, 18, tzinfo=TZ).astimezone(UTC)  # a Wednesday
FRIDAY = datetime(2026, 12, 25, 12, 0, tzinfo=TZ).astimezone(UTC)
MONDAY_9AM = datetime(2026, 12, 28, 9, 0, tzinfo=TZ).astimezone(UTC)
RESET_TEXT = "reset — waiting for new data"
EMPTY_TEXT = "No data yet · open Claude Code"


def snap(window, pct=10.0, resets_in=timedelta(hours=2), age=timedelta(minutes=3), source="statusline"):
    resets_at = None if resets_in is None else NOW + resets_in
    return LimitSnapshot(window, pct, resets_at, NOW - age, source)


def message(n, ts, tokens):
    return MessageUsage(f"m{n}", f"r{n}", ts, "claude-opus-5-5", "p", tokens, 0, 0, 0)


def view(conn, **kwargs):
    kwargs.setdefault("tz", TZ)
    return build_view(conn, NOW, Config(), kwargs.pop("plan", None), **kwargs)


def row(conn, key="five_hour"):
    return next(r for r in view(conn).limits if r.key == key)


@pytest.mark.parametrize(
    "n,s",
    [
        (0, "0"),
        (999, "999"),
        (1_000, "1.0K"),
        (12_300, "12.3K"),
        (999_900, "999.9K"),
        (999_960, "1.0M"),
        (4_500_000, "4.5M"),
        (999_960_000, "1.0B"),
        (1_200_000_000, "1.2B"),
        (1_500_000_000_000, "1500.0B"),
    ],
)
def test_format_tokens(n, s):
    assert format_tokens(n) == s


@pytest.mark.parametrize(
    "seconds,s",
    [
        (0, "just now"),
        (59.9, "just now"),
        (60, "1 min ago"),
        (3599, "59 min ago"),
        (3600, "1h ago"),
        (7300, "2h ago"),
        (90_000, "25h ago"),
    ],
)
def test_format_age(seconds, s):
    assert format_age(seconds) == s


@pytest.mark.parametrize(
    "delta,s",
    [
        (timedelta(hours=2, minutes=14), "Resets in 2h 14m · 11:32 AM"),
        (timedelta(hours=2, minutes=14, seconds=59), "Resets in 2h 14m · 11:32 AM"),
        (timedelta(hours=1), "Resets in 1h 0m · 10:18 AM"),
        (timedelta(minutes=45), "Resets in 45m · 10:03 AM"),
        (timedelta(hours=3), "Resets in 3h 0m · 12:18 PM"),
        (timedelta(hours=15), "Resets in 15h 0m · 12:18 AM"),
        (timedelta(hours=23, minutes=59), "Resets in 23h 59m · 9:17 AM"),
        (timedelta(hours=24), "Resets Thu 9:18 AM"),
        (timedelta(0), RESET_TEXT),
        (timedelta(minutes=-1), RESET_TEXT),
    ],
)
def test_format_reset(delta, s):
    assert format_reset(NOW + delta, NOW, TZ) == s


def test_format_reset_weekday():
    assert format_reset(MONDAY_9AM, FRIDAY, TZ) == "Resets Mon 9:00 AM"


def test_format_reset_defaults_to_system_local_time():
    local = (NOW + timedelta(hours=30)).astimezone()
    assert format_reset(NOW + timedelta(hours=30), NOW, None).endswith(f":{local.minute:02d} {local:%p}")


@pytest.mark.parametrize("pct,c", [(0, "ok"), (59.9, "ok"), (60, "warn"), (84.9, "warn"), (85, "bad")])
def test_bar_color(pct, c):
    assert bar_color(pct, Config()) == c


@pytest.mark.parametrize(
    "key,labels",
    [
        ("five_hour", ("Current session (5-hour)", "5-hour")),
        ("seven_day", ("Weekly · all models", "Weekly")),
        ("seven_day_opus", ("Weekly · Opus", "Weekly · Opus")),
        ("seven_day_oauth_apps", ("Weekly · Oauth Apps", "Weekly · Oauth Apps")),
        ("extra_usage", ("Extra Usage", "Extra Usage")),
    ],
)
def test_window_labels(key, labels):
    assert window_label(key) == labels


def test_empty_db_view(conn):
    v = view(conn)
    assert [r.key for r in v.limits] == ["five_hour", "seven_day"]
    for r in v.limits:
        assert (r.state, r.used_pct, r.color, r.reset_text) == ("empty", None, "ok", EMPTY_TEXT)
        assert (r.source, r.captured_at) == (None, None)
    assert v.tiles == Tiles(0, 0, 0)
    assert v.footer_limits == "No limit data yet"
    assert v.footer_tokens == "Tokens · not read yet"
    assert v.backup_error is None
    assert v.plan is None
    assert not v.stale
    assert len(v.days) == 30
    assert v.days[-1].day == date(2026, 12, 23)


def test_fresh_row(conn):
    store.save_limit_snapshots(conn, [snap("five_hour", pct=72.0, resets_in=timedelta(hours=2, minutes=14))])
    r = row(conn)
    assert (r.state, r.used_pct, r.color, r.source) == ("fresh", 72.0, "warn", "statusline")
    assert r.reset_text == "Resets in 2h 14m · 11:32 AM"
    assert r.captured_at == NOW - timedelta(minutes=3)
    assert (r.label, r.short_label) == ("Current session (5-hour)", "5-hour")


def test_missing_reset_time_gives_no_reset_text(conn):
    store.save_limit_snapshots(conn, [snap("five_hour", resets_in=None)])
    r = row(conn)
    assert (r.state, r.reset_text) == ("fresh", "")


@pytest.mark.parametrize("age,state", [(900, "fresh"), (901, "stale"), (16 * 60, "stale")])
def test_stale_after_15_min(conn, age, state):
    store.save_limit_snapshots(conn, [snap("five_hour", pct=90.0, age=timedelta(seconds=age))])
    v = view(conn)
    r = v.limits[0]
    assert (r.state, r.used_pct, r.color) == (state, 90.0, "bad")
    assert v.stale is (state == "stale")


def test_reset_passed_hides_pct(conn):
    # Old as well as past its reset: "reset" wins over "stale".
    store.save_limit_snapshots(
        conn, [snap("five_hour", pct=90.0, resets_in=timedelta(minutes=-1), age=timedelta(hours=1))]
    )
    v = view(conn)
    r = v.limits[0]
    assert (r.state, r.used_pct, r.color, r.reset_text) == ("reset", None, "ok", RESET_TEXT)
    assert not v.stale
    assert v.footer_limits == "Limits from status line · 1h ago"


def test_row_order(conn):
    windows = ["seven_day_sonnet", "seven_day", "five_hour", "seven_day_opus"]
    store.save_limit_snapshots(conn, [snap(w) for w in windows])
    assert [r.key for r in view(conn).limits] == ["five_hour", "seven_day", "seven_day_opus", "seven_day_sonnet"]


@pytest.mark.parametrize("source,name", [("statusline", "status line"), ("api", "backup")])
def test_limits_footer_uses_oldest_capture(conn, source, name):
    other = "api" if source == "statusline" else "statusline"
    store.save_limit_snapshots(
        conn,
        [
            snap("five_hour", age=timedelta(minutes=20), source=source),
            snap("seven_day", age=timedelta(minutes=3), source=other),
        ],
    )
    assert view(conn).footer_limits == f"Limits from {name} · 20 min ago"


def test_limits_footer_ignores_empty_rows(conn):
    store.save_limit_snapshots(conn, [snap("seven_day", age=timedelta(minutes=3))])
    assert view(conn).footer_limits == "Limits from status line · 3 min ago"


def test_stale_row_shows_its_age(conn):
    store.save_limit_snapshots(
        conn,
        [
            snap("five_hour", resets_in=timedelta(hours=2, minutes=14), age=timedelta(minutes=47, seconds=10)),
            snap("seven_day", resets_in=None, age=timedelta(hours=2, minutes=5)),
            snap("seven_day_opus", age=timedelta(minutes=3)),
        ],
    )
    rows = {r.key: r for r in view(conn).limits}
    assert rows["five_hour"].reset_text == "Resets in 2h 14m · 11:32 AM · 47 min old"
    assert rows["seven_day"].reset_text == "2h old"
    assert rows["seven_day_opus"].reset_text == "Resets in 2h 0m · 11:18 AM"


def test_tokens_footer_and_plan(conn):
    v = view(conn, plan="Max", last_ingest=NOW - timedelta(seconds=75))
    assert v.footer_tokens == "Tokens · 1 min ago"
    assert v.plan == "Max"


def test_tiles_local_days(conn):
    midnight = datetime(2026, 12, 23, tzinfo=TZ)
    store.upsert_messages(
        conn,
        [message(1, midnight - timedelta(minutes=1), 100), message(2, midnight + timedelta(minutes=1), 7)],
    )
    assert view(conn).tiles == Tiles(today=7, week=107, month=107)


def test_tiles_window_edges(conn):
    noon = datetime(2026, 12, 23, 12, 0, tzinfo=TZ)
    ages = {6: 1, 7: 10, 29: 100, 30: 1000}
    store.upsert_messages(conn, [message(d, noon - timedelta(days=d), t) for d, t in ages.items()])
    assert view(conn).tiles == Tiles(today=0, week=1, month=111)


@pytest.mark.parametrize("range_days", [7, 90])
def test_range_changes_days_not_tiles(conn, range_days):
    store.upsert_backfill(conn, {(date(2026, 12, 3), "claude-opus-5-5"): 50})  # 20 days ago
    v = view(conn, range_days=range_days)
    assert len(v.days) == range_days
    assert v.days[0].day == date(2026, 12, 23) - timedelta(days=range_days - 1)
    assert v.days[-1].day == date(2026, 12, 23)
    assert v.tiles == Tiles(0, 0, 50)


def test_backup_error_surfaces(conn):
    store.record_api_status(conn, NOW - timedelta(minutes=10), None)
    store.record_api_status(conn, NOW - timedelta(minutes=5), "Rate limited (HTTP 429)")
    assert view(conn).backup_error == "Rate limited (HTTP 429)"


def test_backup_error_surfaces_without_any_success(conn):
    store.record_api_status(conn, NOW, "Offline")
    assert view(conn).backup_error == "Offline"


def test_backup_error_cleared_by_success(conn):
    store.record_api_status(conn, NOW - timedelta(minutes=5), "Offline")
    store.record_api_status(conn, NOW, None)
    assert view(conn).backup_error is None


def test_backup_error_older_than_success_is_ignored(conn):
    # The store never writes this state itself; the rule is pinned anyway.
    store.record_api_status(conn, NOW, "Offline")
    conn.execute("UPDATE api_status SET last_success = ?", ((NOW + timedelta(minutes=1)).isoformat(),))
    assert view(conn).backup_error is None


def _fresh_core(conn):
    store.save_limit_snapshots(conn, [snap(w, age=timedelta(seconds=20)) for w in ("five_hour", "seven_day")])


def test_old_backup_error_hidden_while_core_rows_are_fresh(conn):
    _fresh_core(conn)
    store.record_api_status(conn, NOW - timedelta(hours=3), "Login token expired")
    v = view(conn)
    assert v.backup_error is None
    assert v.footer_limits == "Limits from status line · just now"


def test_recent_backup_error_shown_even_with_fresh_core_rows(conn):
    _fresh_core(conn)
    store.record_api_status(conn, NOW - timedelta(minutes=2), "Offline")
    assert view(conn).backup_error == "Offline"


def test_old_backup_error_shown_while_a_core_row_is_stale(conn):
    store.save_limit_snapshots(
        conn,
        [snap("five_hour", age=timedelta(hours=3), source="api"), snap("seven_day", age=timedelta(seconds=20))],
    )
    store.record_api_status(conn, NOW - timedelta(hours=3), "Login token expired")
    assert view(conn).backup_error == "Login token expired"


def test_backup_error_never_shown_when_backup_is_off(conn):
    store.record_api_status(conn, NOW, "Offline")
    v = build_view(conn, NOW, Config(backup_source=False), None, tz=TZ)
    assert v.backup_error is None


def test_model_row_the_last_successful_poll_did_not_return_is_hidden(conn):
    store.save_limit_snapshots(
        conn, [snap("seven_day_opus", age=timedelta(hours=2), source="api"), snap("five_hour", source="api")]
    )
    polled = LastPoll(NOW - timedelta(minutes=3), frozenset({"five_hour", "seven_day"}))
    v = view(conn, last_poll=polled)
    assert [r.key for r in v.limits] == ["five_hour", "seven_day"]
    assert not v.stale


def test_model_row_the_last_successful_poll_returned_is_shown_even_if_older(conn):
    """A repeat within a minute isn't saved, so the newest snapshot can predate the poll."""
    store.save_limit_snapshots(conn, [snap("seven_day_opus", age=timedelta(minutes=3), source="api")])
    polled = LastPoll(NOW - timedelta(minutes=2), frozenset({"five_hour", "seven_day", "seven_day_opus"}))
    assert "seven_day_opus" in [r.key for r in view(conn, last_poll=polled).limits]


def test_model_row_newer_than_the_last_successful_poll_is_shown(conn):
    store.save_limit_snapshots(conn, [snap("seven_day_sonnet", age=timedelta(minutes=1), source="statusline")])
    polled = LastPoll(NOW - timedelta(minutes=3), frozenset({"five_hour", "seven_day"}))
    assert "seven_day_sonnet" in [r.key for r in view(conn, last_poll=polled).limits]


def test_model_row_is_kept_before_any_successful_poll(conn):
    store.save_limit_snapshots(conn, [snap("seven_day_opus", age=timedelta(hours=2), source="api")])
    store.record_api_status(conn, NOW - timedelta(minutes=3), None)  # from an earlier run: doesn't count
    assert "seven_day_opus" in [r.key for r in view(conn).limits]


def test_core_rows_the_last_successful_poll_did_not_return_stay(conn):
    store.save_limit_snapshots(conn, [snap("seven_day", age=timedelta(hours=2))])
    polled = LastPoll(NOW - timedelta(minutes=3), frozenset({"five_hour"}))
    assert next(r for r in view(conn, last_poll=polled).limits if r.key == "seven_day").state == "stale"
