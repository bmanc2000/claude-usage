"""Tests for the Qt-free launcher behind the ``claude-usage`` command. No real dialog is ever shown."""

import sys
import types

import pytest

from claude_usage import paths
from claude_usage.cli_tools import widget_launcher


def test_launcher_imports_no_qt():
    """The launcher must load even when PySide6 is broken, so it may not import Qt itself."""
    code = (
        "import sys; import claude_usage.cli_tools.widget_launcher; "
        "sys.exit(3 if any(m.startswith('PySide6') for m in sys.modules) else 0)"
    )
    import subprocess

    assert subprocess.run([sys.executable, "-c", code], check=False).returncode == 0


def test_qt_import_failure_is_shown_and_exits_1(tmp_home, monkeypatch):
    def broken_import(name):
        raise ImportError("DLL load failed while importing QtCore: The specified module could not be found.")

    monkeypatch.setattr(widget_launcher.importlib, "import_module", broken_import)
    monkeypatch.setattr(widget_launcher, "configure_logging", lambda: None)
    shown = []
    with pytest.raises(SystemExit) as exc:
        widget_launcher.main(notify=shown.append)
    assert exc.value.code == 1
    [text] = shown
    assert "couldn't start" in text
    assert "ImportError: DLL load failed while importing QtCore" in text
    assert str(paths.log_path()) in text


def test_qt_import_failure_is_logged(tmp_home, monkeypatch, caplog):
    def broken_import(name):
        raise OSError("cannot load Qt6Core.dll")

    monkeypatch.setattr(widget_launcher.importlib, "import_module", broken_import)
    monkeypatch.setattr(widget_launcher, "configure_logging", lambda: None)
    with pytest.raises(SystemExit):
        widget_launcher.main(notify=lambda text: None)
    assert "cannot load Qt6Core.dll" in caplog.text


def test_launcher_runs_the_widget_when_qt_loads(monkeypatch):
    calls = []
    fake = types.SimpleNamespace(main=lambda: calls.append("main"))
    monkeypatch.setattr(widget_launcher.importlib, "import_module", lambda name: fake)
    widget_launcher.main(notify=lambda text: pytest.fail("no message expected"))
    assert calls == ["main"]
