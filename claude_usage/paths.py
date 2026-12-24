"""Every filesystem location the widget uses, in one place.

Overrides (used by tests): ``CLAUDE_USAGE_HOME`` for the widget's data directory and
``CLAUDE_CONFIG_DIR`` for Claude Code's folder (the same variable Claude Code honors).
"""

import os
from pathlib import Path

APP_DIR_NAME = "claude-usage"


def data_dir() -> Path:
    """The widget's data directory, created if missing."""
    override = os.environ.get("CLAUDE_USAGE_HOME")
    if override:
        d = Path(override)
    else:
        base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        d = Path(base) / APP_DIR_NAME
    d.mkdir(parents=True, exist_ok=True)
    return d


def db_path() -> Path:
    return data_dir() / "usage.db"


def config_path() -> Path:
    return data_dir() / "config.toml"


def log_path() -> Path:
    return data_dir() / "widget.log"


def state_path() -> Path:
    return data_dir() / "state.json"


def claude_dir() -> Path:
    """Claude Code's folder. Only ever read."""
    override = os.environ.get("CLAUDE_CONFIG_DIR")
    return Path(override) if override else Path.home() / ".claude"


def projects_dir() -> Path:
    return claude_dir() / "projects"


def credentials_path() -> Path:
    return claude_dir() / ".credentials.json"


def stats_cache_path() -> Path:
    return claude_dir() / "stats-cache.json"


def system_dir() -> Path:
    r"""Windows' ``System32`` folder, so system tools are started by full path rather than found on ``PATH``."""
    return Path(os.environ.get("SYSTEMROOT", r"C:\Windows")) / "System32"


def long_path(p: Path) -> str:
    r"""Return ``p`` as a string Windows can open even past 260 characters.

    Adds the ``\\?\`` prefix to an absolute Windows drive path once; anything else is returned unchanged.
    """
    s = str(p)
    if s.startswith("\\\\?\\"):
        return s
    if len(s) >= 3 and s[1] == ":" and s[2] in "\\/":
        return "\\\\?\\" + s.replace("/", "\\")
    return s
