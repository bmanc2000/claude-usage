"""Tests for the widget window, chart, tray and single-instance helper.

No test here opens an editor, touches the real profile or talks to a real running widget.
"""

import json
import subprocess
import sys
import time
import uuid
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QGuiApplication, QPalette
from PySide6.QtWidgets import QLabel, QSystemTrayIcon

from claude_usage import paths
from claude_usage.cli_tools import widget as widget_cli
from claude_usage.models import DailyTokens
from claude_usage.ui.chart import TokenChart
from claude_usage.ui.tray import UsageTray
from claude_usage.ui.widget import LimitBar, UsageWidget
from claude_usage.view_model import LimitRow, Tiles, WidgetView

NOW = datetime(2026, 12, 22, 12, 0, tzinfo=UTC)
D = date(2026, 12, 22)


def _row(key, label, short, pct, color, state="fresh", captured=NOW - timedelta(minutes=3)):
    return LimitRow(key, label, short, pct, color, "Resets Mon 9:00 AM", state, "statusline", captured)


def _view(**overrides):
    fields = {
        "plan": "Max plan",
        "limits": [
            LimitRow(
                "five_hour",
                "Current session (5-hour)",
                "5-hour",
                23.0,
                "ok",
                "Resets in 2h 14m · 11:32 AM",
                "fresh",
                "statusline",
                NOW - timedelta(minutes=3),
            ),
            _row("seven_day", "Weekly · all models", "Weekly", 68.0, "warn"),
            _row("seven_day_opus", "Weekly · Opus", "Weekly · Opus", 91.0, "bad"),
        ],
        "tiles": Tiles(today=0, week=29_100_000, month=43_900_000),
        "days": [
            DailyTokens(D - timedelta(days=i), {"Opus": 1000 * i, "Haiku": 10 * i}, None) for i in range(29, -1, -1)
        ],
        "footer_limits": "Limits from status line · 3 min ago",
        "footer_tokens": "Tokens · 1 min ago",
        "backup_error": None,
        "stale": False,
    }
    fields.update(overrides)
    return WidgetView(**fields)


@pytest.fixture
def sample_view():
    return _view()


@pytest.fixture
def empty_view():
    empty = "No data yet · open Claude Code"
    return WidgetView(
        plan=None,
        limits=[
            LimitRow("five_hour", "Current session (5-hour)", "5-hour", None, "ok", empty, "empty", None, None),
            LimitRow("seven_day", "Weekly · all models", "Weekly", None, "ok", empty, "empty", None, None),
        ],
        tiles=Tiles(0, 0, 0),
        days=[],
        footer_limits="No limit data yet",
        footer_tokens="Tokens · not read yet",
        backup_error=None,
        stale=False,
    )


@pytest.fixture
def make_widget(qtbot):
    def make(**kwargs):
        kwargs.setdefault("clock", lambda: NOW)
        w = UsageWidget(**kwargs)
        qtbot.addWidget(w)
        return w

    return make


# --- widget -------------------------------------------------------------------------------------


def test_full_view_renders_rows(make_widget, sample_view):
    w = make_widget()
    w.apply_view(sample_view)
    assert w.limit_labels() == ["Current session (5-hour)", "Weekly · all models", "Weekly · Opus"]
    assert w.width() == 340
    assert "MAX PLAN" in w.texts()


def test_bar_colors_follow_row_color(make_widget, sample_view):
    w = make_widget()
    w.apply_view(sample_view)
    assert [b.fill_color() for b in w.findChildren(LimitBar)] == ["#5fb98b", "#e5b454", "#e5645a"]


def test_compact_shows_two_rows(make_widget, sample_view):
    w = make_widget()
    w.apply_view(sample_view)
    w.set_compact(True)
    assert w.is_compact()
    assert w.limit_labels() == ["5-hour", "Weekly"]
    assert w.width() == 220
    assert "resets 2h 14m" in w.texts()
    assert "resets Mon" in w.texts()


def test_compact_is_shorter_than_full(make_widget, sample_view):
    w = make_widget()
    w.apply_view(sample_view)
    full_height = w.height()
    w.set_compact(True)
    assert 0 < w.height() < full_height


def test_empty_view_renders(make_widget, empty_view):
    w = make_widget()
    w.apply_view(empty_view)
    texts = w.texts()
    assert "No data yet · open Claude Code" in texts
    assert "23%" not in texts and not any(t.endswith("%") for t in texts)
    assert texts.count("0") == 3
    assert all(b.fraction() == 0 for b in w.findChildren(LimitBar))


def test_reset_row_shows_no_percentage(make_widget, sample_view):
    reset = LimitRow(
        "five_hour", "Current session (5-hour)", "5-hour", None, "ok", "reset — waiting for new data", "reset", "x", NOW
    )
    w = make_widget()
    w.apply_view(_view(limits=[reset, *sample_view.limits[1:]]))
    assert "reset — waiting for new data" in w.texts()
    assert "23%" not in w.texts()


def test_footer_full_view(make_widget, sample_view):
    w = make_widget()
    w.apply_view(sample_view)
    assert w.footer_texts() == ("Limits from status line · 3 min ago", "Tokens · 1 min ago")
    assert w.footer_dot_color() == "#5fb98b"


def test_footer_stale_is_yellow(make_widget):
    w = make_widget()
    w.apply_view(_view(stale=True))
    assert w.footer_dot_color() == "#e5b454"


def test_compact_footer_stale_minutes(make_widget):
    old = NOW - timedelta(minutes=47, seconds=30)
    rows = [
        _row("five_hour", "Current session (5-hour)", "5-hour", 23.0, "ok", "stale", old),
        _row("seven_day", "Weekly · all models", "Weekly", 68.0, "warn", "stale", old - timedelta(hours=1)),
        LimitRow("seven_day_opus", "Weekly · Opus", "Weekly · Opus", None, "ok", "x", "empty", None, None),
    ]
    w = make_widget()
    w.apply_view(_view(limits=rows, stale=True))
    w.set_compact(True)
    # The oldest shown row sets the age.
    assert w.footer_texts()[0] == "stale · 107 min"
    assert w.footer_dot_color() == "#e5b454"


def test_compact_footer_fresh_shows_age(make_widget, sample_view):
    w = make_widget()
    w.apply_view(sample_view)
    w.set_compact(True)
    assert w.footer_texts()[0] == "3 min ago"
    assert w.footer_dot_color() == "#5fb98b"


def test_compact_footer_ignores_a_stale_hidden_row(make_widget):
    """Only the two shown rows count in compact mode: a stale per-model row doesn't make it stale."""
    rows = [
        *_view().limits[:2],
        _row("seven_day_opus", "Weekly · Opus", "Weekly · Opus", 91.0, "bad", "stale", NOW - timedelta(hours=2)),
    ]
    w = make_widget()
    w.apply_view(_view(limits=rows, stale=True))
    w.set_compact(True)
    assert w.footer_texts()[0] == "3 min ago"
    assert w.footer_dot_color() == "#5fb98b"
    w.set_compact(False)
    assert w.footer_dot_color() == "#e5b454"


def test_compact_footer_stale_shown_row_with_fresh_view(make_widget):
    """A stale shown row makes the compact footer stale, whatever the view's flag says."""
    old = NOW - timedelta(minutes=50)
    rows = [_row("five_hour", "Current session (5-hour)", "5-hour", 23.0, "ok", "stale", old), *_view().limits[1:]]
    w = make_widget()
    w.apply_view(_view(limits=rows, stale=False))
    w.set_compact(True)
    assert w.footer_texts()[0] == "stale · 50 min"
    assert w.footer_dot_color() == "#e5b454"


def test_backup_error_in_footer(make_widget):
    w = make_widget()
    w.apply_view(_view(backup_error="HTTP 401: token expired"))
    assert w.footer_texts()[0] == "Limits from status line · 3 min ago · backup unavailable"
    assert w.footer_tooltip() == "HTTP 401: token expired"


def test_backup_error_in_compact_footer_keeps_age(make_widget, sample_view):
    w = make_widget()
    w.apply_view(_view(backup_error="Offline"))
    w.set_compact(True)
    assert w.footer_texts()[0] == "3 min ago · backup unavailable"
    assert w.footer_tooltip() == "Offline"


def test_no_backup_error_clears_tooltip(make_widget, sample_view):
    w = make_widget()
    w.apply_view(_view(backup_error="Offline"))
    w.apply_view(sample_view)
    assert w.footer_texts()[0] == "Limits from status line · 3 min ago"
    assert w.footer_tooltip() == ""


def test_stale_row_percentage_is_dim(make_widget, sample_view):
    rows = [
        sample_view.limits[0],
        _row("seven_day", "Weekly · all models", "Weekly", 68.0, "warn", "stale", NOW - timedelta(minutes=47)),
    ]
    w = make_widget()
    w.apply_view(_view(limits=rows, stale=True))
    pct = {lbl.text(): lbl for lbl in w.findChildren(QLabel) if lbl.text().endswith("%")}
    assert pct["68%"].property("role") == "pct-stale"
    assert pct["23%"].property("role") == "pct"
    assert pct["68%"].palette().color(QPalette.ColorRole.WindowText).name() == "#9a9aa6"
    assert pct["23%"].palette().color(QPalette.ColorRole.WindowText).name() == "#ececf1"


def test_visible_widget_makes_room_for_new_rows(make_widget, sample_view, qtbot):
    """Rows rebuilt while the window is on screen count in its height (Qt shows new children later)."""
    reference = make_widget()
    reference.apply_view(sample_view)
    w = make_widget()
    w.show()
    qtbot.waitExposed(w)
    w.apply_view(sample_view)
    assert w.height() == reference.height()
    w.apply_view(sample_view)
    assert w.height() == reference.height()


def test_compact_button_switches_views(make_widget, sample_view, qtbot):
    w = make_widget()
    w.show()
    w.apply_view(sample_view)
    assert w.button("compact").isVisible()
    w.button("compact").click()
    assert w.is_compact()
    assert not w.button("compact").isVisible()
    assert w.button("expand").isVisible()
    w.button("expand").click()
    assert not w.is_compact()


def test_title_bar_tooltip_mentions_double_click(make_widget):
    assert "Double-click" in make_widget().title_bar().toolTip()


def test_pin_toggles_flag(make_widget):
    w = make_widget()
    w.set_pinned(True)
    assert w.windowFlags() & Qt.WindowType.WindowStaysOnTopHint
    assert w.is_pinned()
    w.set_pinned(False)
    assert not (w.windowFlags() & Qt.WindowType.WindowStaysOnTopHint)


def test_window_is_frameless_tool(make_widget):
    w = make_widget()
    flags = w.windowFlags()
    assert flags & Qt.WindowType.FramelessWindowHint
    assert (flags & Qt.WindowType.Tool) == Qt.WindowType.Tool


def test_title_bar_double_click_toggles_compact(make_widget, sample_view, qtbot):
    w = make_widget()
    w.apply_view(sample_view)
    qtbot.mouseDClick(w.title_bar(), Qt.MouseButton.LeftButton, pos=QPoint(40, 10))
    assert w.is_compact()
    qtbot.mouseDClick(w.title_bar(), Qt.MouseButton.LeftButton, pos=QPoint(40, 10))
    assert not w.is_compact()


def test_buttons_emit_signals(make_widget, qtbot):
    w = make_widget()
    w.show()
    with qtbot.waitSignal(w.refresh_requested, timeout=1000):
        w.button("refresh").click()
    with qtbot.waitSignal(w.settings_requested, timeout=1000):
        w.button("settings").click()
    with qtbot.waitSignal(w.hide_requested, timeout=1000):
        w.button("close").click()
    assert not w.isVisible()


def test_range_switch(make_widget, sample_view, qtbot):
    w = make_widget()
    w.apply_view(sample_view)
    assert w.range_days() == 30
    with qtbot.waitSignal(w.range_changed, timeout=1000) as blocker:
        w.button("range7").click()
    assert blocker.args == [7]
    assert w.range_days() == 7
    assert "DAILY TOKENS · LAST 7 DAYS" in w.texts()


def test_state_roundtrip(make_widget, tmp_home):
    state = paths.state_path()
    w = make_widget(state_file=state)
    w.move(100, 200)
    w.set_compact(True)
    w.set_pinned(True)
    w.save_state()
    saved = json.loads(state.read_text(encoding="utf-8"))
    assert saved == {"x": 100, "y": 200, "compact": True, "pinned": True, "range_days": 30}

    w2 = make_widget(state_file=state)
    w2.restore_state()
    assert w2.is_compact() and w2.is_pinned()
    assert (w2.x(), w2.y()) == (100, 200)


def test_state_saved_on_toggle(make_widget, tmp_home):
    state = paths.state_path()
    w = make_widget(state_file=state)
    w.set_compact(True)
    assert json.loads(state.read_text(encoding="utf-8"))["compact"] is True


def test_state_offscreen_is_clamped(make_widget, tmp_home):
    state = paths.state_path()
    state.write_text(json.dumps({"x": -5000, "y": -5000, "compact": False, "pinned": False, "range_days": 7}))
    w = make_widget(state_file=state)
    w.restore_state()
    screen = QGuiApplication.primaryScreen().availableGeometry()
    assert screen.contains(w.frameGeometry())
    assert w.range_days() == 7


@pytest.mark.parametrize("text", ["not json", "[]", '{"x": "a", "compact": 3, "range_days": 12}'])
def test_invalid_state_uses_defaults(make_widget, tmp_home, text):
    state = paths.state_path()
    state.write_text(text)
    w = make_widget(state_file=state)
    w.restore_state()
    assert not w.is_compact() and not w.is_pinned() and w.range_days() == 30
    assert QGuiApplication.primaryScreen().availableGeometry().contains(w.frameGeometry())


def test_no_state_file_means_no_writes(make_widget, tmp_home):
    w = make_widget()
    w.set_compact(True)
    w.show()
    w.hide()
    assert not paths.state_path().exists()


# --- chart --------------------------------------------------------------------------------------


def test_chart_tooltip_backfilled_day(qtbot):
    c = TokenChart()
    qtbot.addWidget(c)
    c.set_days([DailyTokens(D, {"Opus": 5}, None)])
    assert c.tooltip_for(0) == "Tue Dec 22: 5"
    assert "Cache read" not in c.tooltip_for(0)


def test_chart_tooltip_with_types(qtbot):
    c = TokenChart()
    qtbot.addWidget(c)
    by_type = {"input": 1200, "output": 300, "cache_read": 4_500_000, "cache_write": 0}
    c.set_days([DailyTokens(date(2026, 12, 7), {"Opus": 4_000_000, "Haiku": 501_500}, by_type)])
    assert c.tooltip_for(0).splitlines() == [
        "Mon Dec 7: 4.5M",
        "Input: 1.2K",
        "Output: 300",
        "Cache read: 4.5M",
        "Cache write: 0",
    ]


def test_chart_bar_at_and_legend(qtbot):
    c = TokenChart()
    qtbot.addWidget(c)
    c.resize(300, 140)
    days = [DailyTokens(D - timedelta(days=2 - i), {"Opus": 10, "Haiku": 0, "Sonnet": 5 * i}, None) for i in range(3)]
    c.set_days(days)
    assert c.bar_at(5) is days[0]
    assert c.bar_at(150) is days[1]
    assert c.bar_at(295) is days[2]
    assert c.bar_at(-1) is None and c.bar_at(300) is None
    assert c.legend_families() == ["Opus", "Sonnet"]


def test_chart_empty(qtbot):
    c = TokenChart()
    qtbot.addWidget(c)
    c.set_days([])
    assert c.bar_at(10) is None
    assert c.legend_families() == []
    c.grab()  # paints without error


# --- tray ---------------------------------------------------------------------------------------


def test_tray_menu(qtbot):
    enabled = {"on": True}
    tray = UsageTray(autostart_enabled=lambda: enabled["on"])
    menu = tray.contextMenu()
    assert [a.text() for a in menu.actions() if not a.isSeparator()] == ["Show", "Refresh", "Start at login", "Quit"]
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


# --- fix round 1 --------------------------------------------------------------------------------


def _first_screen_area():
    return QGuiApplication.screens()[0].availableGeometry()


def test_state_past_right_edge_is_nudged_inside(make_widget, tmp_home):
    area = _first_screen_area()
    state = paths.state_path()
    x = area.right() + 1 - 340 + 10  # 10 px past the right edge
    y = area.top() + 50
    state.write_text(json.dumps({"x": x, "y": y, "compact": False, "pinned": False, "range_days": 30}))
    w = make_widget(state_file=state)
    w.restore_state()
    assert (w.x(), w.y()) == (area.right() + 1 - w.width(), y)
    assert area.contains(w.frameGeometry())


def test_window_growing_near_bottom_moves_up(make_widget, tmp_home, sample_view):
    area = _first_screen_area()
    state = paths.state_path()
    probe = make_widget()
    empty_height = probe.height()
    y = area.bottom() + 1 - empty_height  # flush with the bottom at the empty-view height
    state.write_text(json.dumps({"x": area.left() + 20, "y": y, "compact": False, "pinned": False, "range_days": 30}))
    w = make_widget(state_file=state)
    w.restore_state()
    assert w.y() == y
    w.apply_view(sample_view)
    assert w.height() > empty_height
    assert area.contains(w.frameGeometry())
    assert w.x() == area.left() + 20


def test_huge_state_numbers_use_default_position(make_widget, tmp_home):
    state = paths.state_path()
    state.write_text(json.dumps({"x": 10**20, "y": 0, "compact": True}))
    w = make_widget(state_file=state)
    w.restore_state()
    area = QGuiApplication.primaryScreen().availableGeometry()
    assert area.contains(w.frameGeometry())
    assert w.is_compact()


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


def test_refresh_failure_shows_in_footer_until_next_view(make_widget, sample_view):
    w = make_widget()
    w.apply_view(sample_view)
    w.show_refresh_error("Couldn't refresh — see widget.log")
    assert w.footer_texts()[0] == "Couldn't refresh — see widget.log"
    assert w.footer_dot_color() == "#e5645a"
    w.apply_view(sample_view)
    assert w.footer_texts()[0] == sample_view.footer_limits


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


class _FakeBlur:
    def __init__(self):
        self.calls: list[tuple[int, bool]] = []

    def __call__(self, hwnd: int, on: bool) -> bool:
        self.calls.append((hwnd, on))
        return True


def test_widget_is_opaque_by_default(make_widget):
    w = make_widget()
    assert w.background_color().alpha() == 255
    assert w.opacity() == 1.0


def test_opacity_sets_background_and_tile_alpha_but_not_text(make_widget, sample_view):
    w = make_widget()
    w.apply_view(sample_view)
    w.set_appearance(opacity=0.5, blur=False)
    assert w.opacity() == 0.5
    assert w.background_color().alpha() == 128
    assert "rgba(35, 35, 40, 128)" in w.styleSheet()  # tiles
    assert w.windowOpacity() == 1.0  # text and bars stay solid


def test_blur_is_applied_to_the_native_window(make_widget, qtbot):
    blur = _FakeBlur()
    w = make_widget(blur_setter=blur)
    w.show()
    qtbot.waitExposed(w)
    w.set_appearance(opacity=0.6, blur=True)
    assert blur.calls[-1] == (int(w.winId()), True)
    w.set_appearance(opacity=0.6, blur=False)
    assert blur.calls[-1] == (int(w.winId()), False)


def test_blur_is_reapplied_after_pinning_recreates_the_window(make_widget, qtbot):
    blur = _FakeBlur()
    w = make_widget(blur_setter=blur)
    w.show()
    qtbot.waitExposed(w)
    w.set_appearance(opacity=0.6, blur=True)
    blur.calls.clear()
    w.set_pinned(True)
    assert (int(w.winId()), True) in blur.calls


def test_blur_off_never_touches_a_window_that_never_had_it(make_widget, qtbot):
    blur = _FakeBlur()
    w = make_widget(blur_setter=blur)
    w.show()
    qtbot.waitExposed(w)
    w.set_pinned(True)
    assert blur.calls == []


def test_config_watcher_reports_saved_appearance(qtbot, tmp_home):
    from claude_usage.config import load_config

    load_config()
    watcher = widget_cli.ConfigWatcher(paths.config_path(), debounce_ms=50)
    path = paths.config_path()
    with qtbot.waitSignal(watcher.changed, timeout=3000) as blocker:
        path.write_text(path.read_text(encoding="utf-8").replace("opacity = 1.0", "opacity = 0.6"), encoding="utf-8")
    assert blocker.args[0].opacity == 0.6
    # Editors often save by replacing the file; the watcher must keep following the path.
    replacement = path.with_suffix(".tmp")
    replacement.write_text(path.read_text(encoding="utf-8").replace("blur = false", "blur = true"), encoding="utf-8")
    with qtbot.waitSignal(watcher.changed, timeout=3000) as blocker:
        _replace_with_retry(replacement, path)
    assert blocker.args[0].blur is True


def _replace_with_retry(src, dst):
    """Rename over a file the way editors do: retry while Windows briefly holds it (antivirus, a reader)."""
    for _ in range(20):
        try:
            src.replace(dst)
            return
        except PermissionError:
            time.sleep(0.05)
    src.replace(dst)


def test_run_wires_config_changes_to_the_widget():
    import inspect

    source = inspect.getsource(widget_cli._run)
    assert "ConfigWatcher" in source
    assert "set_appearance" in source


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
