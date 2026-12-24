"""Qt timers and worker threads that keep the database current and emit a fresh ``WidgetView``.

Ingest, backfill and the backup poll run on the global thread pool, each with its own database
connection. Their results come back to the service's thread through a queued signal, where the
view is rebuilt. A failing job is logged and never stops the timers.
"""

import logging
import math
from contextlib import closing
from datetime import UTC, datetime
from functools import partial
from typing import TYPE_CHECKING

from PySide6.QtCore import QObject, Qt, QThreadPool, QTimer, Signal, Slot

from claude_usage import ingest, limits_api, paths, store
from claude_usage.view_model import REFRESH_FAILED_TEXT, LastPoll, build_view, current_limits

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping
    from pathlib import Path

    from claude_usage.config import Config

_BACKUP_CHECK_S = 60
CORE_WINDOWS = ("five_hour", "seven_day")
_REDRAW_S = 30
_STOP_WAIT_MS = 5000
_REBUILD_FAILURES_SHOWN = 3  # failed redraws in a row before the footer says so

log = logging.getLogger(__name__)


def should_poll_backup(
    now: datetime,
    core_captures: Mapping[str, datetime | None],
    last_attempt: datetime | None,
    has_model_rows: bool,
    cfg: Config,
) -> bool:
    """Whether the backup source is due.

    ``core_captures`` maps each always-shown window (``five_hour``, ``seven_day``) to its newest snapshot
    from any source, or None. The backup is due when any of them is missing or older than
    ``statusline_fresh_s`` and ``backup_interval_s`` has passed since the last attempt, or when per-model
    rows are shown and ``backup_model_interval_s`` has passed.
    """
    if not cfg.backup_source:
        return False
    stale = any(
        captured is None or (now - captured).total_seconds() > cfg.statusline_fresh_s
        for captured in core_captures.values()
    )
    since_try = math.inf if last_attempt is None else (now - last_attempt).total_seconds()
    return (stale and since_try >= cfg.backup_interval_s) or (
        has_model_rows and since_try >= cfg.backup_model_interval_s
    )


class _JobSignals(QObject):
    done = Signal(str, bool)  # job kind, succeeded


def _run_job(signals: _JobSignals, kind: str, job: Callable[[], object]) -> None:
    """Run one job on a pool thread and always report back, so it can't stay marked as in flight."""
    ok = False
    try:
        job()
        ok = True
    except Exception as e:
        # A backup error's message or traceback could quote the access token: class name only.
        detail = type(e).__name__ if kind == "backup" else f"{type(e).__name__}: {e}"
        log.error("The %s job failed: %s", kind, detail)
    finally:
        signals.done.emit(kind, ok)


class UsageService(QObject):
    """Schedules ingest, backup polling and redraws. Use it from one thread, normally the UI's."""

    view_changed = Signal(object)  # WidgetView
    refresh_failed = Signal(str)  # footer text, after several failed redraws in a row

    def __init__(
        self,
        cfg: Config,
        db_path: Path | None = None,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
        poll_fn: Callable = limits_api.poll,
        ingest_fn: Callable = ingest.ingest_all,
    ):
        super().__init__()
        self._cfg = cfg
        self._db_path = db_path
        self._clock = clock
        self._poll_fn = poll_fn
        self._ingest_fn = ingest_fn
        self._pool = QThreadPool.globalInstance()
        self._in_flight: set[str] = set()
        self._stopped = False
        self._plan: str | None = None
        self._range_days = 30
        self._last_ingest: datetime | None = None
        # Kept here too because an attempt that fails on the database is never recorded there.
        self._last_backup_start: datetime | None = None
        self._rebuild_failures = 0
        # Set on a pool thread by a successful backup poll; one attribute assignment, read on the UI thread.
        self._last_poll: LastPoll | None = None

        # No parent: a job that outlives the service still holds a live object to emit on.
        self._signals = _JobSignals()
        self._signals.done.connect(self._job_done, Qt.ConnectionType.QueuedConnection)

        self._timers = [
            self._timer(cfg.ingest_interval_s, self._start_ingest),
            self._timer(_BACKUP_CHECK_S, self._check_backup),
            self._timer(_REDRAW_S, self._rebuild),
        ]

    def _timer(self, seconds: int, slot: Callable[[], None]) -> QTimer:
        timer = QTimer(self)
        timer.setInterval(seconds * 1000)
        timer.timeout.connect(slot)
        return timer

    def start(self) -> None:
        """Emit a view from what is stored, then backfill, ingest, check the backup and start the timers."""
        self._stopped = False
        self._plan = self._read_plan()
        self._rebuild()
        self._start_job("backfill", self._backfill)
        for timer in self._timers:
            timer.start()
        self._start_ingest()
        # Without this, a launch with old or no limits would wait a whole check interval for the backup.
        self._check_backup()

    def stop(self) -> None:
        """Stop the timers and wait a few seconds for running jobs. No views are emitted afterwards."""
        self._stopped = True
        for timer in self._timers:
            timer.stop()
        if not self._pool.waitForDone(_STOP_WAIT_MS):
            log.warning("Background jobs were still running after %s ms", _STOP_WAIT_MS)

    def refresh(self) -> None:
        """Ingest and poll the backup source now. Returns at once; a view follows as each finishes."""
        self._plan = self._read_plan()
        self._start_ingest()
        if self._cfg.backup_source:
            self._start_backup()

    def set_range(self, days: int) -> None:
        """Set how many days the chart covers (7, 30 or 90) and redraw."""
        self._range_days = days
        self._rebuild()

    def _read_plan(self) -> str | None:
        try:
            return limits_api.plan_name(paths.credentials_path())
        except Exception as e:
            log.warning("Could not read the plan name: %s", type(e).__name__)
            return None

    def _start_job(self, kind: str, job: Callable[[], object]) -> bool:
        if self._stopped or kind in self._in_flight:
            return False
        self._in_flight.add(kind)
        self._pool.start(partial(_run_job, self._signals, kind, job))
        return True

    def _start_ingest(self) -> None:
        self._start_job("ingest", self._ingest)

    def _start_backup(self) -> None:
        if self._start_job("backup", self._backup):
            self._last_backup_start = self._clock()

    def _ingest(self) -> None:
        with closing(store.connect(self._db_path)) as conn:
            self._ingest_fn(conn, paths.projects_dir())

    def _backfill(self) -> None:
        with closing(store.connect(self._db_path)) as conn:
            ingest.load_backfill(conn, paths.stats_cache_path())

    def _backup(self) -> None:
        with closing(store.connect(self._db_path)) as conn:
            now = self._clock()
            snaps = self._poll_fn(conn, paths.credentials_path(), now)
        if snaps:  # poll returns [] on failure; a success always has a core window
            self._last_poll = LastPoll(now, frozenset(s.window for s in snaps))

    @Slot(str, bool)
    def _job_done(self, kind: str, ok: bool) -> None:
        self._in_flight.discard(kind)
        if self._stopped:
            return
        if kind == "ingest" and ok:
            self._last_ingest = self._clock()
        self._rebuild()

    def _check_backup(self) -> None:
        try:
            with closing(store.connect(self._db_path)) as conn:
                status = store.get_api_status(conn)
                snaps = current_limits(store.latest_limits(conn), self._last_poll)
                last_attempt = status.last_attempt
            core = {key: snaps[key].captured_at if key in snaps else None for key in CORE_WINDOWS}
            has_model_rows = any(key.startswith("seven_day_") for key in snaps)
            tries = [t for t in (last_attempt, self._last_backup_start) if t is not None]
            due = should_poll_backup(self._clock(), core, max(tries, default=None), has_model_rows, self._cfg)
        except Exception:
            log.exception("Could not check whether the backup source is due")
            return
        if due:
            self._start_backup()

    def _rebuild(self) -> None:
        try:
            with closing(store.connect(self._db_path)) as conn:
                view = build_view(
                    conn,
                    self._clock(),
                    self._cfg,
                    self._plan,
                    self._range_days,
                    last_ingest=self._last_ingest,
                    last_poll=self._last_poll,
                )
        except Exception:
            log.exception("Could not build the view")
            self._rebuild_failures += 1
            if self._rebuild_failures >= _REBUILD_FAILURES_SHOWN:
                self.refresh_failed.emit(REFRESH_FAILED_TEXT)
            return
        self._rebuild_failures = 0
        self.view_changed.emit(view)
