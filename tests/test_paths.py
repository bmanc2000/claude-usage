from pathlib import Path

from claude_usage import paths


def test_data_dir_honors_env(tmp_home):
    assert paths.data_dir() == tmp_home
    assert tmp_home.is_dir()


def test_data_dir_files_live_in_data_dir(tmp_home):
    assert paths.db_path() == tmp_home / "usage.db"
    assert paths.config_path() == tmp_home / "config.toml"
    assert paths.log_path() == tmp_home / "widget.log"
    assert paths.state_path() == tmp_home / "state.json"


def test_data_dir_default_is_localappdata(monkeypatch, tmp_path):
    monkeypatch.delenv("CLAUDE_USAGE_HOME", raising=False)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    assert paths.data_dir() == tmp_path / "claude-usage"


def test_claude_dir_honors_env(claude_dir):
    assert paths.claude_dir() == claude_dir
    assert paths.projects_dir() == claude_dir / "projects"
    assert paths.credentials_path() == claude_dir / ".credentials.json"
    assert paths.stats_cache_path() == claude_dir / "stats-cache.json"


def test_claude_dir_default(monkeypatch):
    monkeypatch.delenv("CLAUDE_CONFIG_DIR", raising=False)
    assert paths.claude_dir() == Path.home() / ".claude"


def test_long_path_prefixes_once():
    assert paths.long_path(Path(r"C:\a\b")) == r"\\?\C:\a\b"
    assert paths.long_path(Path(r"\\?\C:\a")) == r"\\?\C:\a"
