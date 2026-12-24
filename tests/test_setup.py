"""Tests for ``claude-usage-setup``. Only ever touches temporary folders (CLAUDE_CONFIG_DIR, the Startup override)."""

import json
import subprocess
import sys

import pytest

from claude_usage import autostart, paths
from claude_usage.cli_tools import setup

OURS = {"type": "command", "command": "claude-usage-statusline"}


@pytest.fixture
def settings(claude_dir):
    return paths.claude_dir() / "settings.json"


@pytest.fixture
def startup(tmp_path, monkeypatch):
    d = tmp_path / "Startup"
    d.mkdir()
    monkeypatch.setenv("CLAUDE_USAGE_STARTUP_DIR", str(d))
    return d


# --- status line --------------------------------------------------------------------------------


def test_statusline_added_when_none_is_set_and_other_settings_kept(settings):
    settings.write_text(json.dumps({"model": "opus", "env": {"A": "1"}}), encoding="utf-8")
    assert setup.install_statusline() == setup.ADDED
    data = json.loads(settings.read_text(encoding="utf-8"))
    assert data == {"model": "opus", "env": {"A": "1"}, "statusLine": OURS}
    backup = settings.with_name("settings.json.bak-claude-usage")
    assert json.loads(backup.read_text(encoding="utf-8")) == {"model": "opus", "env": {"A": "1"}}


def test_statusline_created_when_settings_file_is_missing(settings):
    assert not settings.exists()
    assert setup.install_statusline() == setup.ADDED
    assert json.loads(settings.read_text(encoding="utf-8")) == {"statusLine": OURS}


def test_statusline_already_ours_is_left_alone(settings):
    settings.write_text(json.dumps({"statusLine": OURS}), encoding="utf-8")
    before = settings.read_bytes()
    assert setup.install_statusline() == setup.ALREADY
    assert settings.read_bytes() == before
    assert not settings.with_name("settings.json.bak-claude-usage").exists()


def test_someone_elses_statusline_is_not_replaced(settings):
    other = {"statusLine": {"type": "command", "command": "my-line.ps1"}}
    settings.write_text(json.dumps(other), encoding="utf-8")
    assert setup.install_statusline() == setup.OTHER
    assert json.loads(settings.read_text(encoding="utf-8")) == other


def test_unreadable_settings_are_not_touched(settings):
    settings.write_text("{ not json", encoding="utf-8")
    assert setup.install_statusline() == setup.INVALID
    assert settings.read_text(encoding="utf-8") == "{ not json"


def test_settings_with_bom_are_read(settings):
    settings.write_bytes(b"\xef\xbb\xbf" + json.dumps({"model": "opus"}).encode())
    assert setup.install_statusline() == setup.ADDED
    assert json.loads(settings.read_text(encoding="utf-8"))["statusLine"] == OURS


def test_existing_backup_is_not_overwritten(settings):
    backup = settings.with_name("settings.json.bak-claude-usage")
    backup.write_text("original", encoding="utf-8")
    settings.write_text("{}", encoding="utf-8")
    setup.install_statusline()
    assert backup.read_text(encoding="utf-8") == "original"


def test_statusline_skipped_without_claude_code(tmp_path, monkeypatch):
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "missing"))
    assert setup.install_statusline() == setup.NO_CLAUDE
    assert not (tmp_path / "missing").exists()


def test_remove_statusline_only_removes_ours(settings):
    settings.write_text(json.dumps({"model": "opus", "statusLine": OURS}), encoding="utf-8")
    assert setup.remove_statusline() is True
    assert json.loads(settings.read_text(encoding="utf-8")) == {"model": "opus"}
    other = {"statusLine": {"type": "command", "command": "mine"}}
    settings.write_text(json.dumps(other), encoding="utf-8")
    assert setup.remove_statusline() is False
    assert json.loads(settings.read_text(encoding="utf-8")) == other


# --- main ---------------------------------------------------------------------------------------


def test_main_autostart_creates_the_shortcut(startup, monkeypatch, capsys):
    calls = []
    monkeypatch.setattr(autostart, "enable", lambda target, args="": calls.append((target, args)))
    assert setup.main(["--autostart"]) == 0
    assert len(calls) == 1
    assert "Start at login: on" in capsys.readouterr().out


def test_main_reports_a_failed_shortcut_without_crashing(startup, monkeypatch, capsys):
    def fail(*_args, **_kwargs):
        raise subprocess.CalledProcessError(1, "powershell")

    monkeypatch.setattr(autostart, "enable", fail)
    assert setup.main(["--autostart"]) == 1
    assert "Could not turn on Start at login" in capsys.readouterr().out


def test_main_statusline_messages(settings, capsys):
    settings.write_text(json.dumps({"statusLine": {"type": "command", "command": "mine"}}), encoding="utf-8")
    assert setup.main(["--statusline"]) == 0
    out = capsys.readouterr().out
    assert "already have a status line" in out
    assert "claude-usage-statusline" in out


def test_main_uninstall_removes_shortcut_and_statusline(settings, startup, monkeypatch, capsys):
    (startup / autostart.SHORTCUT_NAME).write_text("x", encoding="utf-8")
    settings.write_text(json.dumps({"statusLine": OURS}), encoding="utf-8")
    stopped = []
    monkeypatch.setattr(setup, "stop_widget", lambda: stopped.append(True))
    assert setup.main(["--uninstall"]) == 0
    assert stopped == [True]
    assert not (startup / autostart.SHORTCUT_NAME).exists()
    assert "statusLine" not in json.loads(settings.read_text(encoding="utf-8"))
    assert "uv tool uninstall claude-usage" in capsys.readouterr().out


def test_main_without_options_prints_usage(capsys):
    assert setup.main([]) == 2


def test_setup_does_not_import_qt():
    code = "import sys, claude_usage.cli_tools.setup; sys.exit(any(m.startswith('PySide6') for m in sys.modules))"
    assert subprocess.run([sys.executable, "-c", code], check=False).returncode == 0
