"""``claude-usage``: loads the Qt widget, and says so on screen if Qt itself won't load.

Qt-free on purpose. The widget runs under pythonw (no console), so a broken PySide6 install ("DLL load failed while
importing QtCore") would otherwise exit with nothing on screen: here it gets a plain Windows message box instead.
"""

import importlib
import logging
import sys
from contextlib import suppress
from typing import TYPE_CHECKING

from claude_usage.log import configure_logging
from claude_usage.startup_error import startup_message, win32_message_box

if TYPE_CHECKING:
    from collections.abc import Callable

WIDGET_MODULE = "claude_usage.cli_tools.widget"

log = logging.getLogger(__name__)


def main(notify: Callable[[str], object] = win32_message_box) -> None:
    """Import the widget and run it; if the import fails, log it, show ``notify`` a message and exit 1."""
    try:
        widget = importlib.import_module(WIDGET_MODULE)
    except (ImportError, OSError) as error:
        # If logging itself fails there is nowhere to report it; the message box still explains.
        with suppress(Exception):
            configure_logging()
            log.error("Could not load the widget's Qt libraries", exc_info=True)
        try:
            notify(startup_message(error))
        except Exception:
            log.exception("Could not show the startup error")
        sys.exit(1)
    widget.main()


if __name__ == "__main__":
    main()
