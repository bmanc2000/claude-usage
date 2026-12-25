"""Tests for the tray icon, the command's own helpers and the single instance.

No test here opens an editor, touches the real profile or talks to a real running widget.
"""

import subprocess
import sys
import time
import uuid
from pathlib import Path

import pytest
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QSystemTrayIcon

from claude_usage import paths
from claude_usage.cli_tools import widget as widget_cli
from claude_usage.ui.tray import UsageTray

# --- tray ---------------------------------------------------------------------------------------


def test_tray_menu(qtbot):
    enabled = {"on": True}
    tray = UsageTray(on_top=lambda: True, autostart_enabled=lambda: enabled["on"])
    menu = tray.contextMenu()
    assert [a.text() for a in menu.actions() if not a.isSeparator()] == [
        "Show",
        "On top of windows",
        "Refresh",
        "Start at login",
        "Quit",
    ]
    login = tray.action("Start at login")
    tray.sync_autostart()
    assert login.isCheckable() and login.isChecked()
    enabled["on"] = False
    tray.sync_autostart()
    assert not login.isChecked()
    assert not tray.icon().isNull()
    with qtbot.waitSignal(tray.autostart_toggled, timeout=1000) as blocker:
        login.trigger()
    assert blocker.args == [True]
    with qtbot.waitSignal(tray.toggle_requested, timeout=1000):
        tray.activated.emit(QSystemTrayIcon.ActivationReason.Trigger)
    with qtbot.waitSignal(tray.quit_requested, timeout=1000):
        tray.action("Quit").trigger()


# --- entry point helpers ------------------------------------------------------------------------


def test_open_settings_uses_injected_opener(tmp_home):
    opened = []
    widget_cli.open_settings(opener=opened.append)
    assert opened == [paths.config_path()]


def test_second_instance_exits(qtbot, tmp_home):
    """A second launch (a separate process, as in real use) tells the first to show and gets None back."""
    from PySide6.QtWidgets import QApplication

    name = f"claude-usage-test-{uuid.uuid4().hex}"
    server = widget_cli.ensure_single_instance(QApplication.instance(), name=name)
    assert server is not None
    second = (
        "import sys; from PySide6.QtCore import QCoreApplication; "
        "from claude_usage.cli_tools.widget import ensure_single_instance; "
        f"app = QCoreApplication([]); sys.exit(0 if ensure_single_instance(app, name={name!r}) is None else 3)"
    )
    try:
        with qtbot.waitSignal(server.show_requested, timeout=20000):
            proc = subprocess.Popen([sys.executable, "-c", second])
            qtbot.waitUntil(lambda: proc.poll() is not None, timeout=20000)
        assert proc.returncode == 0
    finally:
        server.close()
    assert (tmp_home / "widget.lock").exists() is False


def test_single_instance_listens_on_the_per_user_name_by_default(qtbot, tmp_home, monkeypatch):
    from PySide6.QtWidgets import QApplication

    # A made-up user, so the pipe can't be the real widget's.
    user = f"test-{uuid.uuid4().hex}"
    monkeypatch.setattr(widget_cli.getpass, "getuser", lambda: user)
    server = widget_cli.ensure_single_instance(QApplication.instance())
    try:
        assert server is not None and server.isListening()
        assert server.serverName() == widget_cli.server_name()
        assert user in server.serverName()
    finally:
        server.close()


_RACER = """
import sys
from PySide6.QtCore import QCoreApplication, QTimer
from claude_usage.cli_tools.widget import ensure_single_instance

app = QCoreApplication([])
server = ensure_single_instance(app, name=sys.argv[1])
if server is None:
    sys.exit(0)
print("first", flush=True)
server.show_requested.connect(lambda: print("show", flush=True))
QTimer.singleShot(int(sys.argv[2]), app.quit)
app.exec()
server.close()
sys.exit(5)
"""


def test_racing_launches_start_one_instance(tmp_home, tmp_path):
    """Two launches started back-to-back: exactly one becomes the widget; the other asks it to show."""
    script = tmp_path / "racer.py"
    script.write_text(_RACER, encoding="utf-8")
    name = f"claude-usage-test-{uuid.uuid4().hex}"
    procs = [
        subprocess.Popen([sys.executable, str(script), name, "15000"], stdout=subprocess.PIPE, text=True)
        for _ in range(2)
    ]
    try:
        # The loser exits 0 well before the winner's 15 s timer runs out.
        deadline = time.monotonic() + 12
        while time.monotonic() < deadline and all(p.poll() is None for p in procs):
            time.sleep(0.05)
        exited = [p for p in procs if p.poll() is not None]
        assert len(exited) == 1, "both launches stayed running"
        assert exited[0].returncode == 0
        running = next(p for p in procs if p is not exited[0])
        out, _ = running.communicate(timeout=30)
        assert running.returncode == 5
        assert out.split() == ["first", "show"]
    finally:
        for p in procs:
            if p.poll() is None:
                p.kill()
                p.wait()


def test_main_logs_startup_failure(tmp_home, monkeypatch, caplog):
    def boom():
        raise RuntimeError("cannot start")

    monkeypatch.setattr(widget_cli, "configure_logging", lambda: None)
    monkeypatch.setattr(sys, "excepthook", sys.excepthook)
    monkeypatch.setattr(widget_cli, "_run", boom)
    with pytest.raises(SystemExit) as exc:
        widget_cli.main(notify=lambda text: None)  # never a real message box in tests
    assert exc.value.code == 1
    assert "The widget failed" in caplog.text and "cannot start" in caplog.text


def test_open_settings_falls_back_to_notepad(tmp_home, caplog):
    def no_association(path):
        raise OSError(1155, "No application is associated with the specified file")

    fallback = []
    widget_cli.open_settings(opener=no_association, fallback=fallback.append)
    assert fallback == [paths.config_path()]
    assert "Could not open the settings file" in caplog.text


def test_excepthook_logs_and_keeps_running(monkeypatch, caplog):
    monkeypatch.setattr(sys, "excepthook", sys.excepthook)
    widget_cli.install_excepthook()
    try:
        raise ValueError("slot blew up")
    except ValueError as e:
        sys.excepthook(type(e), e, e.__traceback__)
    assert "Unhandled exception" in caplog.text
    assert "slot blew up" in caplog.text
    assert any(r.exc_info for r in caplog.records)


def test_tests_never_show_real_windows(qapp):
    """Tests run on the offscreen platform (tests/conftest.py), so CI without a display works too."""
    assert QGuiApplication.platformName() == "offscreen"
    assert QGuiApplication.screens()


def test_notepad_fallback_runs_notepad_by_full_path(tmp_home, monkeypatch):
    calls = []
    monkeypatch.setattr(widget_cli.subprocess, "Popen", lambda cmd, **kwargs: calls.append(cmd))
    monkeypatch.setenv("SYSTEMROOT", r"D:\Win")
    widget_cli._open_in_notepad(paths.config_path())
    assert calls == [[str(Path(r"D:\Win") / "System32" / "notepad.exe"), str(paths.config_path())]]


# --- startup failures and refresh failures --------------------------------------------------------


def _fail_startup(monkeypatch, error):
    def boom():
        raise error

    monkeypatch.setattr(widget_cli, "configure_logging", lambda: None)
    monkeypatch.setattr(sys, "excepthook", sys.excepthook)
    monkeypatch.setattr(widget_cli, "_run", boom)


def test_main_shows_startup_failure_on_screen(tmp_home, monkeypatch):
    _fail_startup(monkeypatch, RuntimeError("cannot start\nsecond line"))
    shown = []
    with pytest.raises(SystemExit) as exc:
        widget_cli.main(notify=shown.append)
    assert exc.value.code == 1
    [text] = shown
    assert "couldn't start" in text
    assert "RuntimeError: cannot start" in text
    assert "second line" not in text and "Traceback" not in text
    assert str(paths.log_path()) in text


def test_main_exits_1_even_if_the_message_box_fails(tmp_home, monkeypatch, caplog):
    _fail_startup(monkeypatch, RuntimeError("cannot start"))

    def broken_notify(text):
        raise RuntimeError("no display")

    with pytest.raises(SystemExit) as exc:
        widget_cli.main(notify=broken_notify)
    assert exc.value.code == 1
    assert "no display" in caplog.text


def test_startup_error_uses_qt_message_box(qapp, monkeypatch):
    boxes, fallback = [], []

    class FakeBox:
        @staticmethod
        def critical(parent, title, text):
            boxes.append((title, text))

    monkeypatch.setattr(widget_cli, "QMessageBox", FakeBox)
    widget_cli.show_startup_error("reason", win32_box=fallback.append)
    assert boxes == [("Claude usage", "reason")]
    assert fallback == []


def test_startup_error_falls_back_to_win32_when_qt_fails(monkeypatch):
    class NoQt:
        @staticmethod
        def instance():
            return None

        def __init__(self, *args):
            raise RuntimeError("Qt platform plugin could not be initialized")

    fallback = []
    monkeypatch.setattr(widget_cli, "QApplication", NoQt)
    widget_cli.show_startup_error("reason", win32_box=fallback.append)
    assert fallback == ["reason"]


def test_server_name_is_per_user(monkeypatch):
    monkeypatch.setattr(widget_cli.getpass, "getuser", lambda: "alice")
    alice = widget_cli.server_name()
    monkeypatch.setattr(widget_cli.getpass, "getuser", lambda: "bob")
    bob = widget_cli.server_name()
    assert "alice" in alice and "bob" in bob
    assert alice != bob


def test_server_name_is_safe_for_a_pipe(monkeypatch):
    monkeypatch.setattr(widget_cli.getpass, "getuser", lambda: r"CORP\Jane Doe")
    name = widget_cli.server_name()
    assert name.startswith("claude-usage-widget-")
    assert all(c.isalnum() or c in "-_" for c in name)


# --- appearance ---------------------------------------------------------------------------------


def test_config_watcher_reports_saved_appearance(qtbot, tmp_home):
    from claude_usage.config import load_config

    load_config()
    watcher = widget_cli.ConfigWatcher(paths.config_path(), debounce_ms=50)
    path = paths.config_path()
    with qtbot.waitSignal(watcher.changed, timeout=3000) as blocker:
        path.write_text(path.read_text(encoding="utf-8").replace("opacity = 0.6", "opacity = 0.8"), encoding="utf-8")
    assert blocker.args[0].opacity == 0.8
    # Editors often save by replacing the file; the watcher must keep following the path.
    replacement = path.with_suffix(".tmp")
    replacement.write_text(path.read_text(encoding="utf-8").replace("blur = true", "blur = false"), encoding="utf-8")
    with qtbot.waitSignal(watcher.changed, timeout=3000) as blocker:
        _replace_with_retry(replacement, path)
    assert blocker.args[0].blur is False


def _replace_with_retry(src, dst):
    """Rename over a file the way editors do: retry while Windows briefly holds it (antivirus, a reader)."""
    for _ in range(20):
        try:
            src.replace(dst)
            return
        except PermissionError:
            time.sleep(0.05)
    src.replace(dst)


def test_config_watcher_ignores_other_files_in_the_folder(qtbot, tmp_home):
    from claude_usage.config import load_config

    load_config()
    watcher = widget_cli.ConfigWatcher(paths.config_path(), debounce_ms=50)
    with qtbot.assertNotEmitted(watcher.changed, wait=500):
        (paths.config_path().parent / "usage.db-wal").write_bytes(b"x")


def test_config_watcher_skips_a_save_with_a_typo(qtbot, tmp_home):
    from claude_usage.config import load_config

    load_config()
    watcher = widget_cli.ConfigWatcher(paths.config_path(), debounce_ms=50)
    with qtbot.assertNotEmitted(watcher.changed, wait=500):
        paths.config_path().write_text("opacity = = 0.5\n", encoding="utf-8")


# --- everything together ------------------------------------------------------------------------


def test_run_connects_everything(qtbot, tmp_home, claude_dir, monkeypatch):
    """The real wiring, with an event loop that ends at once."""
    from PySide6.QtWidgets import QApplication

    from claude_usage.service import UsageService
    from claude_usage.ui.controller import StripController
    from claude_usage.ui.state import Theme, load_state

    name = f"claude-usage-test-{uuid.uuid4().hex}"
    monkeypatch.setattr(widget_cli, "server_name", lambda: name)
    monkeypatch.setattr("claude_usage.limits_api.poll", lambda *args: [])
    tmp_home.mkdir(exist_ok=True)
    (tmp_home / "config.toml").write_text("backup_source = false\nopacity = 0.3\nblur = false\n", encoding="utf-8")
    made = {}
    for cls in (UsageService, StripController):
        real = cls.__init__

        def init(self, *args, _real=real, _name=cls.__name__, **kwargs):
            _real(self, *args, **kwargs)
            made[_name] = self

        monkeypatch.setattr(cls, "__init__", init)

    def run():
        controller, service = made["StripController"], made["UsageService"]
        strip = controller.strip
        assert strip.isVisible()
        assert (strip.opacity, strip.backing.wanted) == (0.3, False)
        assert [p.gadget for p in strip.layout_.places] == ["five_hour", "seven_day", "today", "days"]
        controller._chosen("theme", Theme.LIGHT)
        assert load_state(paths.state_path()).theme is Theme.LIGHT
        service.refresh_failed.emit("Couldn't refresh")
        assert controller._view.refresh_error == "Couldn't refresh"
        service._rebuild()
        assert controller._view.refresh_error is None
        return 7

    monkeypatch.setattr(QApplication, "exec", lambda *args: run())
    assert widget_cli._run() == 7
    made["UsageService"].stop()
    assert not made["StripController"].strip.isVisible()


def test_tray_brings_a_strip_behind_windows_back(qtbot):
    on_top = {"on": False}
    tray = UsageTray(autostart_enabled=lambda: False, on_top=lambda: on_top["on"])
    item = tray.action("On top of windows")
    assert not item.isChecked()
    with qtbot.waitSignal(tray.on_top_toggled) as asked:
        item.trigger()
    assert asked.args == [True]
    tray.contextMenu().aboutToShow.emit()  # it shows how things are, not what was clicked
    assert not item.isChecked()
