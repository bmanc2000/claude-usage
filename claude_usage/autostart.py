"""Start at login: a shortcut in the user's Startup folder, created with PowerShell's ``WScript.Shell``.

``CLAUDE_USAGE_STARTUP_DIR`` overrides the Startup folder (used by tests).
"""

import os
import shutil
import subprocess
import sys
from pathlib import Path

from claude_usage import paths

SHORTCUT_NAME = "Claude usage.lnk"
_MODULE_ARGS = "-m claude_usage.cli_tools.widget_launcher"
# Runs on the UI thread: a PowerShell that never returns must not freeze the widget.
POWERSHELL_TIMEOUT_S = 15

# The paths travel in environment variables, so no quoting of user-controlled text is needed.
_PS_SCRIPT = (
    "$s = (New-Object -ComObject WScript.Shell).CreateShortcut($env:CLAUDE_USAGE_LNK); "
    "$s.TargetPath = $env:CLAUDE_USAGE_TARGET; "
    "$s.Arguments = $env:CLAUDE_USAGE_ARGS; "
    "$s.WorkingDirectory = $env:CLAUDE_USAGE_WORKDIR; "
    "$s.Save()"
)


def startup_dir() -> Path:
    """The folder whose shortcuts Windows runs at login."""
    override = os.environ.get("CLAUDE_USAGE_STARTUP_DIR")
    if override:
        return Path(override)
    appdata = os.environ.get("APPDATA") or str(Path.home() / "AppData" / "Roaming")
    return Path(appdata) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup"


def _powershell() -> Path:
    return paths.system_dir() / "WindowsPowerShell" / "v1.0" / "powershell.exe"


def _shortcut() -> Path:
    return startup_dir() / SHORTCUT_NAME


def is_enabled() -> bool:
    return _shortcut().exists()


def enable(target: Path, arguments: str = "") -> None:
    """Create (or replace) the Startup shortcut.

    Raises ``CalledProcessError`` if PowerShell fails, or ``TimeoutExpired`` if it hangs.
    """
    env = {
        **os.environ,
        "CLAUDE_USAGE_LNK": str(_shortcut()),
        "CLAUDE_USAGE_TARGET": str(target),
        "CLAUDE_USAGE_ARGS": arguments,
        "CLAUDE_USAGE_WORKDIR": str(target.parent),
    }
    subprocess.run(
        # By full path, so a powershell.exe earlier on PATH can't stand in. No -ExecutionPolicy: it only
        # governs script files, and -Command runs none.
        [str(_powershell()), "-NoProfile", "-NonInteractive", "-Command", _PS_SCRIPT],
        check=True,
        capture_output=True,
        timeout=POWERSHELL_TIMEOUT_S,
        env=env,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )


def disable() -> None:
    _shortcut().unlink(missing_ok=True)


def launch_target() -> tuple[Path, str]:
    """What the shortcut should start: the installed ``claude-usage.exe``, else ``pythonw -m ...``."""
    exe_dir = Path(sys.executable).parent
    for candidate in (exe_dir / "claude-usage.exe", exe_dir / "Scripts" / "claude-usage.exe"):
        if candidate.exists():
            return candidate, ""
    found = shutil.which("claude-usage")
    if found:
        return Path(found), ""
    pythonw = exe_dir / "pythonw.exe"
    return (pythonw if pythonw.exists() else Path(sys.executable)), _MODULE_ARGS
