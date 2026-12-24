"""The startup error message, and a plain Windows message box that needs no Qt.

Qt-free on purpose: the launcher uses it when PySide6 itself won't load.
"""

import sys

from claude_usage import paths

TITLE = "Claude usage"
_MAX_REASON = 300
_MB_ICONERROR = 0x10
_MB_SETFOREGROUND = 0x10000


def startup_message(error: BaseException) -> str:
    """What the startup message box says: the exception's class and first line, and where the log is.

    No traceback: the log has it.
    """
    first_line = next(iter(str(error).splitlines()), "")
    reason = f"{type(error).__name__}: {first_line}" if first_line else type(error).__name__
    if len(reason) > _MAX_REASON:
        reason = reason[: _MAX_REASON - 1] + "…"
    try:
        where = str(paths.log_path())
    except OSError:  # the data directory itself may be what failed
        where = r"widget.log in %LOCALAPPDATA%\claude-usage"
    return f"The Claude usage widget couldn't start.\n\n{reason}\n\nDetails are in {where}"


def win32_message_box(text: str) -> None:
    """Plain Windows message box, for when Qt itself can't show one."""
    if sys.platform == "win32":
        import ctypes  # only needed on this rare path

        ctypes.windll.user32.MessageBoxW(None, text, TITLE, _MB_ICONERROR | _MB_SETFOREGROUND)
