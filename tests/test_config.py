import logging

import pytest

from claude_usage import paths
from claude_usage.config import Config, load_config


def test_load_config_creates_defaults(tmp_home):
    c = load_config()
    assert c == Config()
    assert paths.config_path().exists()


def test_created_file_round_trips(tmp_home):
    load_config()
    assert load_config() == Config()


def test_load_config_bad_value_falls_back(tmp_home):
    paths.config_path().write_text('warn_pct = "x"\nbackup_source = false\n', encoding="utf-8")
    c = load_config()
    assert c.warn_pct == 60
    assert c.backup_source is False


def test_load_config_int_for_float_is_accepted(tmp_home):
    paths.config_path().write_text("crit_pct = 90\n", encoding="utf-8")
    assert load_config().crit_pct == 90


def test_load_config_decimal_percentages_are_accepted(tmp_home):
    c = _load("warn_pct = 72.5\ncrit_pct = 90.25\n")
    assert (c.warn_pct, c.crit_pct) == (72.5, 90.25)


def test_load_config_bool_for_float_is_rejected(tmp_home):
    assert _load("warn_pct = true\n").warn_pct == Config().warn_pct


def test_load_config_float_for_int_is_rejected(tmp_home):
    assert _load("stale_after_s = 120.5\n").stale_after_s == Config().stale_after_s


def test_load_config_reads_file_with_bom(tmp_home):
    paths.config_path().write_bytes(b"\xef\xbb\xbfwarn_pct = 50\nbackup_source = false\n")
    c = load_config()
    assert c.warn_pct == 50
    assert c.backup_source is False


def test_load_config_ignores_unknown_keys(tmp_home):
    paths.config_path().write_text("foo = 1\n", encoding="utf-8")
    assert load_config() == Config()


def test_load_config_unparseable_file_gives_defaults(tmp_home):
    paths.config_path().write_text("this is = = not toml", encoding="utf-8")
    assert load_config() == Config()


FLOORS = {
    "ingest_interval_s": 10,
    "backup_interval_s": 60,
    "backup_model_interval_s": 60,
    "statusline_fresh_s": 60,
    "stale_after_s": 60,
}


def _load(text):
    paths.config_path().write_text(text, encoding="utf-8")
    return load_config()


@pytest.mark.parametrize("name", FLOORS)
@pytest.mark.parametrize("value", [0, -5])
def test_timing_below_floor_is_raised_with_warning(tmp_home, caplog, name, value):
    with caplog.at_level(logging.WARNING):
        c = _load(f"{name} = {value}\n")
    assert getattr(c, name) == FLOORS[name]
    assert name in caplog.text and "minimum" in caplog.text


@pytest.mark.parametrize("name", FLOORS)
def test_timing_at_floor_is_kept(tmp_home, caplog, name):
    with caplog.at_level(logging.WARNING):
        c = _load(f"{name} = {FLOORS[name]}\n")
    assert getattr(c, name) == FLOORS[name]
    assert caplog.text == ""


@pytest.mark.parametrize("name", FLOORS)
def test_timing_valid_value_is_unchanged(tmp_home, name):
    assert getattr(_load(f"{name} = 1234\n"), name) == 1234


@pytest.mark.parametrize(
    ("text", "warn", "crit"),
    [
        ("warn_pct = -10\n", 0, 85),
        ("crit_pct = 150\n", 60, 100),
        ("warn_pct = 0\ncrit_pct = 100\n", 0, 100),
        ("warn_pct = 50\ncrit_pct = 70\n", 50, 70),
        ("warn_pct = 70\ncrit_pct = 70\n", 70, 70),
    ],
)
def test_percentages_clamped_to_0_100(tmp_home, text, warn, crit):
    c = _load(text)
    assert (c.warn_pct, c.crit_pct) == (warn, crit)


@pytest.mark.parametrize("text", ["warn_pct = 90\ncrit_pct = 80\n", "warn_pct = 95\n", "crit_pct = -1\nwarn_pct = 5\n"])
def test_warn_above_crit_falls_back_to_defaults(tmp_home, caplog, text):
    with caplog.at_level(logging.WARNING):
        c = _load(text)
    assert (c.warn_pct, c.crit_pct) == (60, 85)
    assert "warn_pct" in caplog.text and "crit_pct" in caplog.text


def test_out_of_range_percentage_is_logged(tmp_home, caplog):
    with caplog.at_level(logging.WARNING):
        _load("crit_pct = 150\n")
    assert "crit_pct" in caplog.text


def test_default_file_documents_minimums(tmp_home):
    load_config()
    text = paths.config_path().read_text(encoding="utf-8")
    for name, floor in FLOORS.items():
        help_line = text.split(f"\n{name} =")[0].rsplit("\n", 1)[-1]
        assert f"minimum {floor}" in help_line
    assert "0-100" in text
