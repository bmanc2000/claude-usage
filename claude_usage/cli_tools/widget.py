"""``claude-usage``: the desktop widget, with its tray icon and a single running instance."""

import getpass
import logging
import os
import re
import subprocess
import sys
import time
from typing import TYPE_CHECKING, override

from PySide6.QtCore import QCoreApplication, QLockFile, QObject, Signal
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import QApplication, QMessageBox

from claude_usage import autostart, paths
from claude_usage.config import load_config
from claude_usage.log import configure_logging
from claude_usage.startup_error import TITLE, startup_message, win32_message_box

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

_SERVER_PREFIX = "claude-usage-widget"
_SHOW = b"show"
_CONNECT_MS = 500
_NOTIFY_WAIT_S = 3.0  # how long a later launch keeps trying while the first is still starting
_RETRY_S = 0.1
LOCK_NAME = "widget.lock"

log = logging.getLogger(__name__)


def server_name() -> str:
    """The single-instance pipe name for this Windows user.

    Local server names are machine-wide on Windows, so a shared name would let one user's launch
    find another user's widget. Characters a pipe name can't safely hold become ``_``.
    """
    try:
        user = getpass.getuser()
    except OSError:
        user = "unknown"
    return f"{_SERVER_PREFIX}-{re.sub(r'[^A-Za-z0-9_-]', '_', user)}"


class InstanceServer(QLocalServer):
    """Listens for later launches; emits ``show_requested`` when one asks the window to come forward.

    Holds the instance lock, if given, until ``close``.
    """

    show_requested = Signal()

    def __init__(self, parent: QObject | None = None, lock: QLockFile | None = None) -> None:
        super().__init__(parent)
        self._lock = lock
        self.newConnection.connect(self._accept)

    @override
    def close(self) -> None:
        super().close()
        if self._lock is not None:
            self._lock.unlock()
            self._lock = None

    def _accept(self) -> None:
        while self.hasPendingConnections():
            sock = self.nextPendingConnection()
            sock.readyRead.connect(lambda s=sock: self._read(s))
            sock.disconnected.connect(sock.deleteLater)
            self._read(sock)

    def _read(self, sock: QLocalSocket) -> None:
        if sock.bytesAvailable() and _SHOW in bytes(sock.readAll().data()):
            self.show_requested.emit()


def _ask_first_to_show(name: str) -> bool:
    """Send ``show`` to the running instance, retrying while it may still be starting its server."""
    deadline = time.monotonic() + _NOTIFY_WAIT_S
    while True:
        sock = QLocalSocket()
        sock.connectToServer(name)
        if sock.waitForConnected(_CONNECT_MS):
            sock.write(_SHOW)
            # Closing waits for the bytes to go out; destroying a socket with unsent data would drop them.
            sock.disconnectFromServer()
            if sock.state() != QLocalSocket.LocalSocketState.UnconnectedState:
                sock.waitForDisconnected(_CONNECT_MS)
            return True
        if time.monotonic() >= deadline:
            return False
        time.sleep(_RETRY_S)


def ensure_single_instance(app: QCoreApplication, name: str | None = None) -> InstanceServer | None:
    """Return a listening server if this is the first instance; else tell the first to show and return None.

    A lock file in the data directory decides which launch is first: on Windows a second
    ``QLocalServer.listen`` on the same name also succeeds, so the server alone cannot. The server only
    carries the "show" message.
    """
    name = name or server_name()
    lock = QLockFile(str(paths.data_dir() / LOCK_NAME))
    lock.setStaleLockTime(0)  # never by age; a lock left by a process that is gone is still taken over
    if not lock.tryLock(0):
        if not _ask_first_to_show(name):
            log.warning("Another widget holds the lock but did not answer")
        return None
    QLocalServer.removeServer(name)
    server = InstanceServer(app, lock)
    if not server.listen(name):
        log.warning("Could not listen for other instances: %s", server.errorString())
    return server


def _open_in_notepad(path: Path) -> None:
    subprocess.Popen([str(paths.system_dir() / "notepad.exe"), str(path)])


def open_settings(
    opener: Callable[[Path], object] | None = None,
    fallback: Callable[[Path], object] | None = None,
) -> None:
    """Open ``config.toml`` in the user's editor; Notepad when no app is associated with ``.toml``."""
    path = paths.config_path()
    try:
        (opener or os.startfile)(path)
    except OSError:
        log.warning("Could not open the settings file with its associated app; trying Notepad", exc_info=True)
        try:
            (fallback or _open_in_notepad)(path)
        except OSError:
            log.exception("Could not open the settings file")


def _log_uncaught(exc_type, exc, tb) -> None:
    if issubclass(exc_type, KeyboardInterrupt):
        sys.__excepthook__(exc_type, exc, tb)
        return
    log.error("Unhandled exception", exc_info=(exc_type, exc, tb))


def install_excepthook() -> None:
    """Log exceptions raised in Qt slots (otherwise lost under pythonw); the app keeps running."""
    sys.excepthook = _log_uncaught


def _set_autostart(on: bool) -> None:
    try:
        if on:
            target, arguments = autostart.launch_target()
            autostart.enable(target, arguments)
        else:
            autostart.disable()
    except Exception:
        log.exception("Could not change Start at login")


def _toggle(widget) -> None:
    if widget.isVisible():
        widget.hide()
    else:
        _bring_forward(widget)


def _bring_forward(widget) -> None:
    widget.show()
    widget.raise_()
    widget.activateWindow()


def _run() -> int:
    app = QApplication.instance() or QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    server = ensure_single_instance(app)
    if server is None:
        log.info("Another widget is running; asked it to show")
        return 0

    # Imported after the single-instance check, so a launch that only asks the first to show skips them.
    from claude_usage.service import UsageService
    from claude_usage.ui.tray import UsageTray
    from claude_usage.ui.widget import UsageWidget

    service = UsageService(load_config())
    widget = UsageWidget(state_file=paths.state_path())
    tray = UsageTray(autostart_enabled=autostart.is_enabled)

    widget.refresh_requested.connect(service.refresh)
    widget.range_changed.connect(service.set_range)
    widget.settings_requested.connect(open_settings)
    service.view_changed.connect(widget.apply_view)
    service.refresh_failed.connect(widget.show_refresh_error)
    server.show_requested.connect(lambda: _bring_forward(widget))
    tray.show_requested.connect(lambda: _bring_forward(widget))
    tray.toggle_requested.connect(lambda: _toggle(widget))
    tray.refresh_requested.connect(service.refresh)
    tray.autostart_toggled.connect(_set_autostart)
    tray.autostart_toggled.connect(lambda _on: tray.sync_autostart())
    tray.quit_requested.connect(app.quit)
    app.aboutToQuit.connect(service.stop)

    widget.restore_state()
    service.set_range(widget.range_days())
    tray.show()
    widget.show()
    service.start()
    try:
        return app.exec()
    finally:
        widget.save_state()
        server.close()


def show_startup_error(text: str, win32_box: Callable[[str], object] = win32_message_box) -> None:
    """Show ``text`` in a Qt message box; fall back to a Windows one if Qt can't start."""
    try:
        app = QApplication.instance() or QApplication(sys.argv)
        if not isinstance(app, QApplication):
            raise TypeError("a QCoreApplication can't show message boxes")
        QMessageBox.critical(None, TITLE, text)
    except Exception:
        log.warning("Qt could not show the startup error; using a Windows message box", exc_info=True)
        win32_box(text)


def main(notify: Callable[[str], object] = show_startup_error) -> None:
    """Run the widget. A startup failure is logged and shown in a message box (pythonw has no console)."""
    try:
        configure_logging()
        install_excepthook()
        code = _run()
    except Exception as error:
        log.exception("The widget failed")
        try:
            notify(startup_message(error))
        except Exception:
            log.exception("Could not show the startup error")
        sys.exit(1)
    sys.exit(code)


if __name__ == "__main__":
    main()
