"""Tests for the Startup-folder shortcut. Only ever writes into a temporary Startup folder."""

import logging
import subprocess
import sys
from pathlib import Path

import pytest

from claude_usage import autostart
from claude_usage.cli_tools import widget as widget_cli


@pytest.fixture
def startup(tmp_path, monkeypatch):
    d = tmp_path / "Startup"
    d.mkdir()
    monkeypatch.setenv("CLAUDE_USAGE_STARTUP_DIR", str(d))
    return d


def test_startup_dir_override(startup):
    assert autostart.startup_dir() == startup


def test_startup_dir_default(monkeypatch, tmp_path):
    monkeypatch.delenv("CLAUDE_USAGE_STARTUP_DIR", raising=False)
    monkeypatch.setenv("APPDATA", str(tmp_path))
    assert autostart.startup_dir() == tmp_path / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup"


@pytest.mark.skipif(sys.platform != "win32", reason="WScript.Shell is Windows only")
def test_autostart_enable_disable(startup):
    assert not autostart.is_enabled()
    autostart.enable(Path(sys.executable))
    assert autostart.is_enabled()
    assert (startup / "Claude usage.lnk").exists()
    autostart.disable()
    assert not autostart.is_enabled()
    autostart.disable()  # already gone: no error


@pytest.mark.skipif(sys.platform != "win32", reason="WScript.Shell is Windows only")
def test_enable_with_quote_in_path(tmp_path, monkeypatch):
    d = tmp_path / "it's Startup"
    d.mkdir()
    monkeypatch.setenv("CLAUDE_USAGE_STARTUP_DIR", str(d))
    autostart.enable(Path(sys.executable), arguments="-m claude_usage.cli_tools.widget")
    assert (d / "Claude usage.lnk").exists()


def test_enable_passes_paths_through_environment(startup, monkeypatch):
    calls = []

    def fake_run(cmd, **kwargs):
        calls.append((cmd, kwargs))

    monkeypatch.setattr(autostart.subprocess, "run", fake_run)
    target = Path("C:/Program Files/x/claude-usage.exe")
    autostart.enable(target)
    cmd, kwargs = calls[0]
    assert kwargs["check"] is True and kwargs["capture_output"] is True
    assert str(target) not in " ".join(cmd)
    env = kwargs["env"]
    assert env["CLAUDE_USAGE_LNK"] == str(startup / "Claude usage.lnk")
    assert env["CLAUDE_USAGE_TARGET"] == str(target)
    assert env["CLAUDE_USAGE_WORKDIR"] == str(target.parent)


def test_launch_target_prefers_installed_exe(tmp_path, monkeypatch):
    scripts = tmp_path / "Scripts"
    scripts.mkdir()
    (scripts / "python.exe").write_bytes(b"")
    exe = scripts / "claude-usage.exe"
    exe.write_bytes(b"")
    monkeypatch.setattr(autostart.sys, "executable", str(scripts / "python.exe"))
    assert autostart.launch_target() == (exe, "")


def test_launch_target_falls_back_to_pythonw(tmp_path, monkeypatch):
    (tmp_path / "python.exe").write_bytes(b"")
    (tmp_path / "pythonw.exe").write_bytes(b"")
    monkeypatch.setattr(autostart.sys, "executable", str(tmp_path / "python.exe"))
    monkeypatch.setattr(autostart.shutil, "which", lambda name: None)
    assert autostart.launch_target() == (tmp_path / "pythonw.exe", "-m claude_usage.cli_tools.widget_launcher")


def test_enable_runs_powershell_by_full_path_without_bypass(startup, monkeypatch):
    calls = []
    monkeypatch.setattr(autostart.subprocess, "run", lambda cmd, **kwargs: calls.append(cmd))
    monkeypatch.setenv("SYSTEMROOT", r"D:\Win")
    autostart.enable(Path("C:/x/claude-usage.exe"))
    cmd = calls[0]
    assert cmd[0] == str(Path(r"D:\Win") / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe")
    assert "-ExecutionPolicy" not in cmd and "Bypass" not in cmd
    assert cmd[1:4] == ["-NoProfile", "-NonInteractive", "-Command"]


def test_enable_gives_powershell_a_timeout(startup, monkeypatch):
    seen = {}
    monkeypatch.setattr(autostart.subprocess, "run", lambda cmd, **kwargs: seen.update(kwargs))
    autostart.enable(Path("C:/x/claude-usage.exe"))
    assert seen["timeout"] == autostart.POWERSHELL_TIMEOUT_S == 15


def test_hung_powershell_fails_like_any_other_error(startup, monkeypatch, caplog):
    def hang(cmd, **kwargs):
        raise subprocess.TimeoutExpired(cmd, kwargs["timeout"])

    monkeypatch.setattr(autostart.subprocess, "run", hang)
    with pytest.raises(subprocess.TimeoutExpired):
        autostart.enable(Path("C:/x/claude-usage.exe"))
    monkeypatch.setattr(autostart, "launch_target", lambda: (Path("C:/x/claude-usage.exe"), ""))
    with caplog.at_level(logging.ERROR):
        widget_cli._set_autostart(True)  # logged, never raised into the UI
    assert "Start at login" in caplog.text
    assert not autostart.is_enabled()
