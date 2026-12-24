"""``claude-usage-setup``: turn on Start at login and the Claude Code status line, or undo both.

Run by the one-line installer (``install.ps1``) after ``uv tool install``. Qt-free, so it starts fast.
This is the one place that writes to Claude Code's folder, and only ``settings.json``'s ``statusLine`` key,
after keeping a backup; a status line someone else set is never replaced.
"""

import argparse
import json
import subprocess
import sys

from claude_usage import autostart, paths

COMMAND = "claude-usage-statusline"
STATUSLINE = {"type": "command", "command": COMMAND}
BACKUP_SUFFIX = ".bak-claude-usage"

ADDED = "added"
ALREADY = "already"
OTHER = "other"
INVALID = "invalid"
NO_CLAUDE = "no-claude"


def _settings_path():
    return paths.claude_dir() / "settings.json"


def _read(settings) -> dict | None:
    """The settings as a dict; ``{}`` when the file is missing; ``None`` when it can't be used."""
    if not settings.exists():
        return {}
    try:
        data = json.loads(settings.read_text(encoding="utf-8-sig"))
    except OSError, ValueError:
        return None
    return data if isinstance(data, dict) else None


def _write(settings, data: dict) -> None:
    tmp = settings.with_name(settings.name + ".tmp-claude-usage")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    tmp.replace(settings)


def _is_ours(entry: object) -> bool:
    return isinstance(entry, dict) and entry.get("command") == COMMAND


def install_statusline() -> str:
    """Set Claude Code's status line to ours unless one is already set. Returns one of the status constants."""
    if not paths.claude_dir().is_dir():
        return NO_CLAUDE
    settings = _settings_path()
    data = _read(settings)
    if data is None:
        return INVALID
    current = data.get("statusLine")
    if _is_ours(current):
        return ALREADY
    if current is not None:
        return OTHER
    backup = settings.with_name(settings.name + BACKUP_SUFFIX)
    if settings.exists() and not backup.exists():
        backup.write_bytes(settings.read_bytes())
    _write(settings, {**data, "statusLine": STATUSLINE})
    return ADDED


def remove_statusline() -> bool:
    """Remove the status line if it is ours. Returns whether anything changed."""
    settings = _settings_path()
    data = _read(settings)
    if not data or not _is_ours(data.get("statusLine")):
        return False
    _write(settings, {k: v for k, v in data.items() if k != "statusLine"})
    return True


def stop_widget() -> None:
    """Close a running widget, which locks its .exe. Not running is fine."""
    taskkill = paths.system_dir() / "taskkill.exe"
    subprocess.run([str(taskkill), "/IM", "claude-usage.exe", "/F"], capture_output=True, check=False, timeout=15)


_STATUSLINE_MESSAGES = {
    ADDED: "Claude Code status line: set to claude-usage-statusline (backup: settings.json.bak-claude-usage)",
    ALREADY: "Claude Code status line: already set",
    OTHER: (
        "Claude Code status line: you already have a status line, so it was left alone. To use this one, set\n"
        f'  "statusLine": {json.dumps(STATUSLINE)}\n'
        "in ~/.claude/settings.json (see the README)"
    ),
    INVALID: "Claude Code status line: ~/.claude/settings.json could not be read, so it was left alone",
    NO_CLAUDE: "Claude Code status line: skipped, Claude Code's folder (~/.claude) was not found",
}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="claude-usage-setup", description=__doc__.splitlines()[0])
    parser.add_argument("--autostart", action="store_true", help="start the widget when you sign in to Windows")
    parser.add_argument(
        "--statusline", action="store_true", help="set Claude Code's status line to claude-usage-statusline"
    )
    parser.add_argument("--uninstall", action="store_true", help="close the widget and undo both of the above")
    args = parser.parse_args(argv)
    if not (args.autostart or args.statusline or args.uninstall):
        parser.print_usage()
        return 2

    status = 0
    if args.uninstall:
        stop_widget()
        autostart.disable()
        print("Start at login: off")
        if remove_statusline():
            print("Claude Code status line: removed")
        print("Now run: uv tool uninstall claude-usage")
        return 0
    if args.autostart:
        try:
            target, arguments = autostart.launch_target()
            autostart.enable(target, arguments)
            print("Start at login: on")
        except (OSError, subprocess.SubprocessError) as e:
            print(f"Could not turn on Start at login ({type(e).__name__}); use the tray menu instead")
            status = 1
    if args.statusline:
        print(_STATUSLINE_MESSAGES[install_statusline()])
    return status


if __name__ == "__main__":
    sys.exit(main())
