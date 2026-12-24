# Claude Usage Widget — Architecture

Status: draft for approval · 2026-12-23. See [spec.md](spec.md) for what and why.

## Stack

The repo was started from a uv + Taskfile cookiecutter template. Everything the template provides is kept as generated unless listed under "Changes to the template output" below.

- Python 3.14 (`requires-python = ">=3.14,<3.99"`), managed with uv. Build backend: hatchling (`hatchling>=1.33`) with `hatch_dynamic_version.py`. Versioning: bump-my-version (`.bumpversion.toml`), starting at `1.0.0-dev0`. Dev tools are in `[dependency-groups]` (PEP 735).
- Code style: current 3.14 idioms. Annotations are evaluated lazily (PEP 649/749), so imports used only in annotations sit under `if TYPE_CHECKING:` and no module needs `from __future__ import annotations`. Type aliases use the `type` statement (PEP 695); value types are `@dataclass(frozen=True, slots=True)`; Qt method overrides carry `@typing.override`.
- Tasks: the template's `Taskfile.yaml` (`task dependencies`, `task lint`, `task format`, `task tidy`, `task test`, `task build`, version bumps). Added: `task run` (start the widget from the repo), `task install` (`uv tool install --reinstall .`), `task check-api` (see Testing).
- Lint and format: ruff with the template's settings (line length 120), `target-version = "py314"`, and these rule families on top of the template's `E W F I B C4 UP`: `RUF`, `SIM`, `PTH`, `PIE`, `DTZ`, `FURB`, `PERF`, `TC`. The exceptions kept on purpose are listed in `CLAUDE.md`. pre-commit with the template's hooks.
- Tests: pytest (9 or later) with pytest-cov, configured in the native `[tool.pytest]` table (`--cov=claude_usage`, reports under `build/`).
- UI: **PySide6-Essentials** (Qt Widgets). The chart is drawn with `QPainter`; no QtCharts and no web engine. Chosen over pywebview because Qt gives native frameless, always-on-top and tray-icon support with no browser runtime.
- Storage: SQLite through the standard library `sqlite3` module (see Database).
- Installed with `uv tool install git+https://github.com/bmanc2000/claude-usage` (or `uv tool install .` from a clone, which is what `task install` runs), which provides two commands:
  - `claude-usage`: the widget. Declared under `[project.gui-scripts]` so Windows starts it with no console window. Its entry point is the Qt-free `cli_tools/widget_launcher.py:main`, so a broken Qt install still gets a message box.
  - `claude-usage-statusline`: the status line command, under `[project.scripts]` like the template's other CLI tools.

## Layout

Flat package at the repo root, with command entry points in `cli_tools/`, as in the template:

```
claude-usage/
├── claude_usage/
│   ├── __init__.py          # template: exports __version__
│   ├── version.py           # template: __version__, updated by bump-my-version
│   ├── paths.py             # %LOCALAPPDATA%\claude-usage, ~/.claude locations, long-path helper
│   ├── config.py            # load/create config.toml with defaults
│   ├── store.py             # SQLite schema, migrations, reads/writes
│   ├── models.py            # dataclasses: LimitSnapshot, MessageUsage, DailyTokens
│   ├── statusline.py        # status line logic: format the line, save rate_limits
│   ├── limits_api.py        # backup source: the only code that knows about /api/oauth/usage
│   ├── ingest.py            # session-log and stats-cache ingestion
│   ├── service.py           # timers: ingest, backup polling, staleness; feeds the UI
│   ├── autostart.py         # Startup-folder shortcut on/off
│   ├── startup_error.py     # Qt-free startup error text and Win32 message box
│   ├── ui/
│   │   ├── __init__.py
│   │   ├── widget.py        # main window, full and compact views
│   │   ├── chart.py         # stacked bar chart widget
│   │   └── tray.py          # tray icon and menu
│   └── cli_tools/
│       ├── __init__.py
│       ├── widget_launcher.py  # main() for claude-usage: Qt-free, imports widget.py
│       ├── widget.py        # the widget's main(): single instance, wiring, event loop
│       ├── statusline.py    # main() for claude-usage-statusline
│       └── check_api.py     # main() behind `task check-api` (not installed as a command)
├── tests/
│   ├── __init__.py
│   ├── conftest.py
│   ├── fixtures/            # sanitized log lines, status line JSON, API responses
│   └── test_*.py            # one per module
├── docs/
│   ├── spec.md
│   ├── architecture.md
│   ├── plan.md
│   └── mockup/
├── pyproject.toml, uv.lock, Taskfile.yaml, hatch_dynamic_version.py
├── .bumpversion.toml, .pre-commit-config.yaml, .gitignore
├── README.md, RELEASE_NOTES.md, CLAUDE.md, LICENSE
└── .github/ (dependabot.yml, workflows/lint-test-build.yml, workflows/release.yml)
```

### Changes to the template output

- Remove the template's samples: `some_module.py`, `cli_tools/dummy_printer.py`, `cli_tools/dir_printer.py`, `resources/dummy.json` and their `pyproject.toml` entries and tests.
- `requires-python` set to `>=3.14,<3.99`.
- Dependencies: `PySide6-Essentials` (runtime); `pytest-qt` (dev).
- Add `[project.gui-scripts]` for the widget.
- Add the three Taskfile tasks named above.
- Add `CLAUDE.md` working notes.
- The template's publishing workflows, its feature-branch versioning and its private package index options are removed. CI uses public actions only (see CI and releases).
- `.cookiecutter.json` is removed, and the MIT `LICENSE` added.

## Settings (`config.py`)

`config.toml` is read as UTF-8 with or without a BOM (Notepad may add one). It is created with every key, its default and a comment naming its limits. A value of the wrong type is ignored (the default is used). Timings below a floor are raised to it with a warning in `widget.log`, so a 0 can never make a timer spin: `ingest_interval_s` ≥ 10; `backup_interval_s`, `backup_model_interval_s`, `statusline_fresh_s`, `stale_after_s` ≥ 60. `warn_pct` and `crit_pct` accept decimals and are clamped into 0–100; if `warn_pct` is then above `crit_pct`, both fall back to 60/85 with a warning.

## Data directory

`%LOCALAPPDATA%\claude-usage\` (for example `C:\Users\<you>\AppData\Local\claude-usage\`): `usage.db`, `config.toml`, `widget.log` (rotating, 1 MB × 3), `state.json` (window position, view, pin).

This is deliberately the **local** (not roaming) app data folder: it is in the user profile but never synced by OneDrive or roaming profiles, because syncing a SQLite file while it is open can corrupt it.

## Database

One SQLite file, `usage.db`, opened with the standard library `sqlite3` module. No database server and no ORM.

- **Two writers, safely.** The widget and the status line command both write. The file uses WAL journal mode so readers never block writers, and every connection sets a busy timeout (200 ms for the status line, 5 s for the widget). The status line command skips its save rather than wait longer.
- **Schema versions.** `PRAGMA user_version` holds the schema version (currently 2). `store.py` has an ordered list of migration steps; on open, it applies any steps above the file's version inside one transaction. Whoever opens the file first (widget or status line) creates or migrates it. Steps are split on `;`, so each statement must be simple. Version 2 adds the index on `message_usage(ts)`.
- **Time.** All timestamps are stored as UTC ISO-8601 text and converted to local time only for display and for day buckets.
- **Size.** Roughly a few MB per year. Nothing is pruned.
- **Backup.** It's one file: copy `usage.db` while the widget is closed, or use `sqlite3 usage.db ".backup copy.db"` any time.

```sql
CREATE TABLE limit_snapshot (
  id INTEGER PRIMARY KEY,
  captured_at TEXT NOT NULL,      -- UTC ISO-8601
  source TEXT NOT NULL,           -- 'statusline' | 'api'
  window TEXT NOT NULL,           -- 'five_hour' | 'seven_day' | 'seven_day_opus' | ...
  used_pct REAL NOT NULL,         -- 0..100
  resets_at TEXT                  -- UTC ISO-8601, nullable
);
CREATE INDEX limit_snapshot_window_time ON limit_snapshot(window, captured_at);

CREATE TABLE message_usage (
  message_id TEXT NOT NULL,
  request_id TEXT NOT NULL,
  ts TEXT NOT NULL,               -- UTC ISO-8601 from the log line
  model TEXT NOT NULL,
  project TEXT NOT NULL,          -- project folder name under ~/.claude/projects
  input_tokens INTEGER, output_tokens INTEGER,
  cache_read_tokens INTEGER, cache_write_tokens INTEGER,
  PRIMARY KEY (message_id, request_id)
);
CREATE INDEX message_usage_ts ON message_usage(ts);  -- schema version 2: daily totals filter by time

CREATE TABLE daily_backfill (    -- from stats-cache.json, used only for days with no message_usage rows; upserted, never deleted
  day TEXT NOT NULL, model TEXT NOT NULL, tokens INTEGER NOT NULL,
  PRIMARY KEY (day, model)
);

CREATE TABLE ingest_file (
  path TEXT PRIMARY KEY, size INTEGER, mtime REAL, offset INTEGER
);

CREATE TABLE api_status (        -- one row: health of the backup source
  id INTEGER PRIMARY KEY CHECK (id = 1),
  last_attempt TEXT, last_success TEXT, last_error TEXT
);
```

Status line writes go only into `limit_snapshot`. A status line snapshot is written only when values differ from the latest status line row for that window, or when that row is more than 60 seconds old, so the table doesn't fill with duplicates. Snapshots are kept forever (a few MB per year).

## Status line command

1. Read stdin JSON. Print the line first: model `display_name`, a 10-block context bar from `context_window.used_percentage`, and ` · 5h NN%` when `rate_limits.five_hour` is present. Use UTF-8 output.
2. Then save each present `rate_limits` window to the database, with a 200 ms SQLite busy timeout. Any exception in saving is swallowed and written to `widget.log`. The printed line never depends on the save.
3. Target: under 300 ms total. Import only standard-library modules (no Qt).

Configured in `~/.claude/settings.json` as `"statusLine": {"type": "command", "command": "claude-usage-statusline"}`. `task install` does not edit settings; the README documents the change, and it's applied once during setup.

## Backup source (`limits_api.py`)

All knowledge of the undocumented endpoint lives in this one module.

- **When:** decided per core window. Every 5 minutes (`backup_interval_s`) while `five_hour` or `seven_day` has no snapshot from any source newer than 10 minutes (`statusline_fresh_s`), plus on the refresh button and once at startup. A fresh snapshot of one window does not count for the other: the status line may report only one of them. Per-model weekly windows normally only come from here, so when they're shown, the backup also runs every 15 minutes (`backup_model_interval_s`) even while both core windows are fresh. The 5- and 15-minute intervals count from the last attempt, successful or not.
- **Request:** `GET https://api.anthropic.com/api/oauth/usage` with `Authorization: Bearer <accessToken>` and `anthropic-beta: oauth-2025-04-20` (the value in the installed Claude Code at the time of writing), 10-second timeout, using `urllib`.
- **Token:** read `claudeAiOauth.accessToken` and `expiresAt` from `~/.claude/.credentials.json` on each call. If it's expired, skip and record "login token expired; open Claude Code to refresh it". Never refresh, write, or log the token. Never log response headers.
- **Response parsing:** treat every top-level key whose value is an object that has **both** a numeric `utilization` (0–100) **and** a `resets_at` key (ISO-8601 string with offset, or null) as a window, so new windows show up without code changes. Keys whose value is `null` are skipped. `extra_usage` (monthly extra-usage spend) has `utilization` but no `resets_at`, so it is correctly not a window. If neither `five_hour` nor `seven_day` parses, that is a failure recorded in `api_status.last_error` ("Unexpected response format").
- **Failure:** any error updates `api_status`. It never clears or overwrites status line data. The footer appends "backup unavailable" (tooltip: the error) only while the backup is on, no success has happened since, and either a core row is stale or empty or the failure is younger than 15 minutes (`stale_after_s`). An old failure is not shown while fresh status line data makes the backup unnecessary.
- **Off switch:** `backup_source = false` in the config.

> Verified with a real call on 2026-12-23; see "Backup endpoint, verified 2026-12-23" in `CLAUDE.md`.

## Picking what to show

For each window, show the newest snapshot from either source. The two core windows (`five_hour`, `seven_day`) are always shown. A per-model window (`seven_day_*` and any other key) that the last successful backup call did not return is dropped, unless its newest snapshot is newer than that call (the status line can report one): the endpoint sends null for a window that went away and nothing is saved for it, so without this its last snapshot would be shown, go stale, and keep the 15-minute model polling going forever. The service keeps that call's time and window set in memory (`LastPoll`); timestamps alone can't decide it, because a snapshot repeating the previous one within 60 seconds isn't saved. Before the first successful backup call since start, nothing is dropped (`view_model.current_limits`, used both for the view and for deciding whether model rows are shown). If its `resets_at` is in the past, show "reset — waiting for new data". Stale means older than 15 minutes: a stale row adds its age to its sub-line (`Resets in 2h 14m · 11:32 AM · 47 min old`) and draws its percentage dim (`#9a9aa6`). The footer gives the source and age of the **oldest** row with data, so no row looks newer than it is (the compact view uses its two shown rows, and so do its stale text and dot). A backup warning is appended to the footer, never put in its place.

## Token ingestion (`ingest.py`)

- Every 60 seconds and at startup, scan `~/.claude/projects/**/*.jsonl`. Open paths with the `\\?\` prefix: some project paths exceed 260 characters.
- For each file, read from the saved offset when the size grew and mtime changed; start over at 0 when the file shrank. Only complete lines are read; a partial last line waits for the next scan.
- Keep lines where `type == "assistant"` and `message.usage` exists. Upsert by `(message.id, requestId)`: Claude Code writes the same message several times while streaming, and the last copy wins.
- Day buckets use the **local** date of `timestamp`. Tokens = input + output + cache read + cache write. Checked against `/stats` on 2026-12-14: 12,611,159 from both.
- Model family comes from the model id (`opus`, `sonnet`, `haiku`, `fable`, else Other). Synthetic or empty model ids are skipped.
- **Backfill:** at startup, upsert `stats-cache.json` `dailyModelTokens` into `daily_backfill` per (day, model). Rows are never deleted, so days the cache later drops keep their totals. Daily totals use message rows when they exist, and backfill otherwise.

Ingestion runs on a worker thread (`QThreadPool`) so the UI never blocks. Its own SQLite connection is used.

## UI

- Frameless `QWidget` with `Qt.Tool` (no taskbar button) and `WindowStaysOnTopHint` toggled by the pin. A rounded dark panel drawn in `paintEvent`. Colors follow the mockup.
- Redraws from the database every 30 seconds (relative times tick) and after each ingest or backup call.
- Chart: a custom `QWidget`; hovering over a bar shows a tooltip.
- Single instance: a `QLockFile` `widget.lock` in the data directory decides which launch is first (on Windows a second `QLocalServer.listen` on the same name also succeeds, so the server alone cannot). A lock left by a process that is gone is taken over. Local server names are machine-wide on Windows, so the name is per user: otherwise a second user's launch on the same PC would reach the first user's widget. A later launch connects to the `QLocalServer` named `claude-usage-widget-<user>` (the Windows user name, with characters other than letters, digits, `-` and `_` replaced by `_`), retrying for up to 3 seconds while the first is still starting, sends `show` and exits.
- Start at login: a shortcut to `claude-usage.exe` in `shell:startup`, created and removed from the tray menu. It is made with `WScript.Shell` through Windows PowerShell, started by full path (`%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe -NoProfile -NonInteractive -Command …`), so no other `powershell.exe` on `PATH` can stand in. There is no `-ExecutionPolicy` flag: it governs script files only, has no effect on `-Command`, and looks suspicious to security software. The paths travel in environment variables, so nothing user-controlled is quoted into the command. PowerShell gets 15 seconds; a timeout is logged like any other failure, so a hung PowerShell can't freeze the UI. The Notepad fallback for the settings file is also started by full path (`%SystemRoot%\System32\notepad.exe`).
- Startup errors: the widget runs under `pythonw`, which has no console. If `main()` fails before the event loop runs, it logs the traceback, shows a message box titled "Claude usage" with the exception class, the first line of its message and the `widget.log` path (no traceback), and exits 1. It uses `QMessageBox.critical` when a `QApplication` exists or can be created, else the Win32 `MessageBoxW`. The `claude-usage` command points at the Qt-free `cli_tools/widget_launcher.py`, which imports `cli_tools/widget.py` inside a try: if PySide6 won't load (`ImportError`, or `OSError` such as "DLL load failed while importing QtCore"), it logs that and shows the same message through the Win32 box, then exits 1. `task run` and the Start at login `pythonw -m` fallback go through the launcher too. The shared text and the Win32 box live in the Qt-free `startup_error.py`.
- Redraw errors: if building the view fails three times in a row, the service emits `refresh_failed` and the footer shows "Couldn't refresh — see widget.log" with a red dot until the next good view.

## Testing

- Unit tests for parsing (status line JSON, API response shapes including missing fields, log lines with duplicates, partial lines, file shrink), daily aggregation, and window selection and staleness rules. Fixtures are sanitized real samples.
- The status line command is tested end to end (stdin in, line out, row saved), including a broken database path (the line still prints) and timing.
- The UI has a smoke test (pytest-qt): it builds with a seeded database and renders both views.
- No test calls the real endpoint. A manual `task check-api` prints the parsed windows (never the token) to confirm the format.

## Appearance

- `opacity` (0.1–1.0) is the alpha of the window background and the token tiles; text, bars and the chart are drawn
  solid. `blur` turns on Windows blur-behind for the native window through `claude_usage/winblur.py`
  (`SetWindowCompositionAttribute`, `ACCENT_ENABLE_BLURBEHIND`), and on Windows 11 asks DWM for rounded corners so the
  blurred area matches the rounded panel. Failures are logged and ignored.
- Both apply when `config.toml` is saved: `cli_tools.widget.ConfigWatcher` watches the file and its folder, reloads
  after a short delay, and calls `UsageWidget.set_appearance`. Other settings still need a restart.

## Installer

- `scripts/install.ps1` is the one-line installer (`irm …/releases/latest/download/install.ps1 | iex`). It installs uv
  if missing, closes a running widget, runs `uv tool install --reinstall --python 3.14 <release wheel>`, then
  `claude-usage-setup --autostart --statusline`, and starts the widget. Running it again updates.
- `claude-usage-setup` (`cli_tools/setup.py`, Qt-free) turns on Start at login, sets Claude Code's status line only when
  none is set (backup `settings.json.bak-claude-usage`, written through a temporary file), and with `--uninstall` closes
  the widget and undoes both.

## CI and releases

- `.github/workflows/lint-test-build.yml` runs on `windows-latest` (the app is Windows-only) for pull requests, pushes to `main` and by hand: `actions/checkout`, `astral-sh/setup-uv`, Task installed with `uv tool install go-task-bin`, then `task build` (which runs lint and test first), with `QT_QPA_PLATFORM=offscreen`.
- `.github/workflows/release.yml` runs by hand on `main` only. It refuses a dev version, runs `task build`, then creates the tag `v<version>` on the commit it built and a GitHub Release with `dist/*` attached and the top section of `RELEASE_NOTES.md` as notes, attaches `scripts/install.ps1` with the version filled in, then bumps `main` to the next dev version (input `next_dev_version`: patch by default, minor, major or none) and pushes that commit as `github-actions[bot]`. `task gh:release` starts it. `scripts/release_notes.py` keeps `RELEASE_NOTES.md` in step: `task bump-version:dev-to-prod` retitles its top section, `task bump-version:prod-to-dev` adds a new one.
- Dependabot updates the actions and the uv lock weekly.

## Fragility summary

| Claude Code changes… | Effect |
|---|---|
| Status line fields (documented) | Unlikely. Limits come from the backup until fixed |
| The usage endpoint or its format | Footer appends "backup unavailable" while the backup is needed; status line limits keep working; per-model rows go stale |
| Session log format | Token numbers stop updating; history in the database stays intact |
| Credentials file location or format | Same as an endpoint change |

## Decisions made during review

- **Plan name:** from `claudeAiOauth.subscriptionType` in the credentials file (for example `max` → "Max plan"); left out when missing.
- **Unknown limit windows:** labeled from their key (`seven_day_sonnet` → "Weekly · Sonnet"; other keys title-cased).
- **Backfilled days** (from `stats-cache.json`) have only per-model totals, so their chart tooltip shows the total without the token-type split.
- **First run:** whichever starts first, the widget or the status line command, creates the database and schema.
- **Partly deleted logs:** a day whose logs Claude Code deleted before the widget ever read them may undercount. That's accepted; anything already read is kept for good.
