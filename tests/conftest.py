"""Test configuration and fixtures for claude_usage."""

import os
from contextlib import closing

import pytest

from claude_usage import store

# Never show real windows, and run on CI runners without a display. Set before pytest-qt creates the
# QApplication; child processes started by tests inherit it. (pytest-qt 4.5 has no ini option for this.)
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


@pytest.fixture
def tmp_home(tmp_path, monkeypatch):
    """Redirect the widget's data directory away from the real profile."""
    home = tmp_path / "claude-usage-home"
    monkeypatch.setenv("CLAUDE_USAGE_HOME", str(home))
    return home


@pytest.fixture
def claude_dir(tmp_path, monkeypatch):
    """Redirect Claude Code's folder away from the real profile."""
    d = tmp_path / "dot-claude"
    (d / "projects").mkdir(parents=True)
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(d))
    return d


@pytest.fixture
def real_fonts(qapp):
    """Segoe UI, for tests about the width of texts: Qt's offscreen platform has no fonts of its own."""
    from pathlib import Path

    from PySide6.QtGui import QFontDatabase

    from claude_usage.ui import theme

    folder = Path(os.environ.get("SYSTEMROOT", r"C:\Windows")) / "Fonts"
    fonts = [QFontDatabase.addApplicationFont(str(folder / name)) for name in ("segoeui.ttf", "seguisb.ttf")]
    if -1 in fonts:
        pytest.skip("Segoe UI is not installed")
    for cached in (theme.font, theme.text_width):
        cached.cache_clear()
    yield
    for font in fonts:
        QFontDatabase.removeApplicationFont(font)
    for cached in (theme.font, theme.text_width):
        cached.cache_clear()


@pytest.fixture
def conn(tmp_path):
    """A fresh database, closed on teardown."""
    with closing(store.connect(tmp_path / "u.db")) as c:
        yield c
