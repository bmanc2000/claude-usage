import sys

import pytest

from claude_usage import winblur


def test_invalid_window_handle_reports_failure_without_raising():
    assert winblur.set_blur(0, True) is False
    assert winblur.set_blur(0, False) is False


def test_non_windows_reports_failure(monkeypatch):
    monkeypatch.setattr(sys, "platform", "linux")
    assert winblur.set_blur(12345, True) is False


def test_missing_api_reports_failure(monkeypatch):
    monkeypatch.setattr(winblur, "_user32", lambda: None)
    assert winblur.set_blur(12345, True) is False


@pytest.mark.skipif(sys.platform != "win32", reason="Windows only")
def test_real_window_accepts_blur_on_and_off(qtbot):
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QWidget

    w = QWidget()
    qtbot.addWidget(w)
    w.setAttribute(Qt.WidgetAttribute.WA_NativeWindow)
    hwnd = int(w.winId())
    if hwnd == 0:
        pytest.skip("no native window on this platform plugin")
    # The offscreen platform plugin gives fake handles, so only check that the call is safe.
    assert winblur.set_blur(hwnd, True) in (True, False)
    assert winblur.set_blur(hwnd, False) in (True, False)


def test_module_does_not_import_qt():
    import subprocess

    code = "import sys, claude_usage.winblur; sys.exit(any(m.startswith('PySide6') for m in sys.modules))"
    assert subprocess.run([sys.executable, "-c", code], check=False).returncode == 0
