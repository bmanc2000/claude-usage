"""``claude-usage``: the desktop widget, with its tray icon and a single running instance."""

import getpass
import logging
import os
import re
import subprocess
import sys
import time
import tomllib
from typing import TYPE_CHECKING, override

from PySide6.QtCore import QCoreApplication, QFileSystemWatcher, QLockFile, QObject, QTimer, Signal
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


class ConfigWatcher(QObject):
    """Emits ``changed`` with a fresh ``Config`` shortly after the settings file is saved.

    Editors often save by writing a new file and renaming it over the old one, after which Qt stops
    watching the path; it is added again on every change. A short delay lets the save finish first.
    """

    changed = Signal(object)

    def __init__(self, path: Path, debounce_ms: int = 300, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._path = path
        self._watcher = QFileSystemWatcher(self)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(debounce_ms)
        self._timer.timeout.connect(self._reload)
        self._last = self._read()
        self._watcher.fileChanged.connect(lambda _path: self._timer.start())
        # A rename over the file can show up only as a change to its folder.
        self._watcher.directoryChanged.connect(lambda _path: self._timer.start())
        self._watch()

    def _watch(self) -> None:
        if str(self._path) not in self._watcher.files() and self._path.exists():
            self._watcher.addPath(str(self._path))
        if str(self._path.parent) not in self._watcher.directories() and self._path.parent.exists():
            self._watcher.addPath(str(self._path.parent))

    def _read(self) -> bytes | None:
        try:
            return self._path.read_bytes()
        except OSError:
            return None

    def _reload(self) -> None:
        self._watch()
        # The folder also holds usage.db and widget.log, which change all the time: only a new settings file counts.
        current = self._read()
        if current is None or current == self._last:
            return
        self._last = current
        try:
            tomllib.loads(current.decode("utf-8-sig"))
        except ValueError as e:  # a typo mid-edit: keep the current look rather than snapping to the defaults
            log.warning("Not applying %s: %s", self._path, e)
            return
        cfg = load_config(self._path)
        self._last = self._read()  # load_config may have appended new settings
        self.changed.emit(cfg)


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


def _run() -> int:
    app = QApplication.instance() or QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    server = ensure_single_instance(app)
    if server is None:
        log.info("Another widget is running; asked it to show")
        return 0

    # Imported after the single-instance check, so a launch that only asks the first to show skips them.
    from claude_usage.service import UsageService
    from claude_usage.ui.controller import StripController
    from claude_usage.ui.displays import current_displays
    from claude_usage.ui.state import Layer, load_state, save_state
    from claude_usage.ui.tray import UsageTray

    cfg = load_config()
    service = UsageService(cfg)
    state_path = paths.state_path()
    state = load_state(state_path, current_displays())
    controller = StripController(state, save=lambda new: save_state(state_path, new))
    controller.set_appearance(cfg.opacity, cfg.blur)
    controller.watch_displays()
    # Appearance settings apply on save; the others still need a restart.
    config_watcher = ConfigWatcher(paths.config_path(), parent=app)
    config_watcher.changed.connect(lambda c: controller.set_appearance(c.opacity, c.blur))
    tray = UsageTray(autostart_enabled=autostart.is_enabled, on_top=lambda: controller.state.layer is Layer.TOP)

    controller.refresh_requested.connect(service.refresh)
    controller.settings_requested.connect(open_settings)
    service.view_changed.connect(controller.show_view)
    service.refresh_failed.connect(controller.show_refresh_error)
    server.show_requested.connect(lambda: controller.set_shown(True))
    tray.show_requested.connect(lambda: controller.set_shown(True))
    tray.on_top_toggled.connect(controller.set_on_top)
    tray.toggle_requested.connect(controller.toggle_shown)
    tray.refresh_requested.connect(service.refresh)
    tray.autostart_toggled.connect(_set_autostart)
    tray.autostart_toggled.connect(lambda _on: tray.sync_autostart())
    tray.quit_requested.connect(app.quit)
    app.aboutToQuit.connect(service.stop)

    tray.show()
    service.start()  # which gives the strip its first numbers
    controller.set_shown(True)
    try:
        return app.exec()
    finally:
        controller.close()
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
