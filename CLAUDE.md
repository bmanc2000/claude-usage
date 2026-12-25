# claude-usage — working notes

Read `docs/spec.md`, `docs/architecture.md` and `docs/plan.md` first.

## Shape of the project

Started from a uv + Taskfile cookiecutter template; layout: flat `claude_usage/` package, entry points in
`cli_tools/`:

- `claude-usage` (GUI script, no console): the desktop widget. The entry point is the Qt-free
  `cli_tools/widget_launcher.py`, which imports `cli_tools/widget.py` so a broken PySide6 still gets a message box.
- `claude-usage-statusline`: Claude Code's status line command; also saves plan-limit snapshots.

Everything Qt lives under `claude_usage/ui/`, `claude_usage/service.py` and `cli_tools/widget.py`. The rest is Qt-free
and must stay that way: the status line command must start in well under 300 ms, and `cli_tools/widget_launcher.py`
must load when PySide6 doesn't.

## Where data lives

- `%LOCALAPPDATA%\claude-usage\` — `usage.db` (SQLite, WAL), `config.toml`, `widget.log`, `state.json`.
  Tests redirect it with `CLAUDE_USAGE_HOME`.
- Claude Code's folder `~\.claude\` (or `CLAUDE_CONFIG_DIR`) is only ever read, with one exception:
  `claude-usage-setup` (`cli_tools/setup.py`) sets or removes the `statusLine` key in `settings.json`, never replacing
  someone else's status line, after keeping a backup. Tests redirect the folder with `CLAUDE_CONFIG_DIR`.
- The OAuth access token in `~\.claude\.credentials.json` is read only by `limits_api.py`, sent only to
  `api.anthropic.com`, and never logged, printed, or put in an exception message.

## Things that look wrong but aren't

- `tzdata` is a dev dependency only: Python on Windows has no IANA time zone database, and tests use
  `ZoneInfo("America/Los_Angeles")`.
- `store.connect` retries the switch to WAL: when two connections open a new file at once, it fails immediately with
  "database is locked" whatever the busy timeout.
- The status line prints and flushes before it touches the database or sets up logging, so a slow or broken save never
  blanks the line.
- Ingestion rereads a log from offset 0 when it shrank or the byte before the saved offset isn't a newline (the file was
  replaced). Rereading is safe because messages are upserted by `(message_id, request_id)`.
- Open settings file falls back to Notepad because stock Windows has no app associated with `.toml`.
- Worker jobs and `sys.excepthook` log errors because the widget runs under `pythonw`, which has no stderr.
- A failed backup job logs only the exception class name: the message or traceback could quote the access token.
- `ingest.py` has a per-file ruff ignore for `PTH`: session logs are opened through `\\?\` long-path strings with
  `os.stat`/`os.walk`/`open()`, and `test_ingest.py` patches `ingest.open` to simulate a locked file. The long-path setup
  in `test_ingest.py` carries matching `# noqa: PTH…` comments.
- `tests/test_store.py` builds a naive datetime (`# noqa: DTZ001`) on purpose: the store must reject it.
- The value dataclasses use `slots=True`, so `Config.warn_pct` on the class is a slot descriptor, not the default. Read
  defaults from an instance (`Config().warn_pct`) or `dataclasses.fields(Config)`.
- Imports used only in annotations live under `if TYPE_CHECKING:` (ruff `TC`). That's safe on 3.14 because annotations
  are evaluated lazily; don't move such a name back out unless it's used at runtime.
- `cli_tools.widget.main(notify=...)` and `cli_tools.widget_launcher.main(notify=...)` take the startup-error notifier. Tests must always pass one: the default opens a
  real modal message box, which hangs the test run (even on the offscreen platform).
- Start at login runs PowerShell by full path and without `-ExecutionPolicy Bypass` on purpose: the flag does nothing for
  `-Command` and trips security software. Don't add it back.
- Timing settings below their minimums are raised, not rejected (`config.MINIMUMS`), so a 0 can't spin a timer.
- `warn_pct`/`crit_pct` defaults are float literals (`60.0`): `load_config` takes each field's type from its default, so
  an int default would reject `72.5`.
- The single-instance pipe name includes the Windows user name (`cli_tools.widget.server_name()`): local server names
  are machine-wide, so a shared name lets one user's launch reach another user's widget. The lock file is already per
  user, in `%LOCALAPPDATA%`.
- Per-model windows (`seven_day_*`) that the last successful backup poll since start did not return are dropped
  (`view_model.current_limits`, `LastPoll`), because the endpoint sends null for a window that went away and nothing is
  saved for it. The rule uses the set of returned windows, not timestamps: `save_limit_snapshots` skips a repeat within
  60 s, so a returned window's newest snapshot can predate the poll. A snapshot newer than the poll (status line) is
  kept; the core windows `five_hour`/`seven_day` are never dropped; before the first successful poll since start (the
  set lives in memory in `UsageService`), nothing is dropped.
- `.superpowers/` (local agent notes) is excluded from the sdist in `pyproject.toml`: it is ignored by its own nested
  `.gitignore`, which hatch doesn't read.

- Blur is a second window directly beneath each glass window (`win32/glass.py`, Qt-free), not a window effect on the
  Qt window. `ui/glass.py` must keep it following. Opacity is the tint's alpha, not `setWindowOpacity`, so text stays
  solid (`setWindowOpacity(0)` is only used to hide the toolbar while its grip is dragged).
- `GlassWindow.setVisible` calls `follow` after showing: Qt sends the Show event before the native move of a window
  that was hidden, so the glass would go to the old place.
- `placement.snap` keeps the current edge while it is near, so sliding into a corner doesn't flip the strip to the other
  edge. Only the strip's long sides count for snapping.
- An unknown version of a known model family is priced at the family's newest price and flagged as guessed
  (`pricing.py`).
- Schema version 3 empties `ingest_file` on purpose, so the logs are read again and fill the new columns.
- Cache writes are orange and cache reads blue because winfo shows drive writes and reads that way.
- The `uv` in PATH may be too old for `uv.lock` (it needs 0.9 or later). Use `uv tool run uv@latest`.
- `ConfigWatcher` also watches the settings folder (a save that renames a new file over `config.toml` may only show up
  there) and emits only when the file's bytes changed, because `usage.db` and `widget.log` in the same folder change
  constantly.
- `load_config` appends settings missing from an existing `config.toml`, with their help comments, so users see options
  added in newer versions. It never rewrites lines that are there, and leaves a file it can't parse alone.

- `scripts/install.ps1` has no global `$ErrorActionPreference = 'Stop'`: in Windows PowerShell 5.1 that turns any
  stderr line from a native program (uv prints progress there) into a fatal error. It checks `$LASTEXITCODE` instead.
  It runs inside `& { ... }` because `irm ... | iex` runs in the caller's scope. `__VERSION__` is filled in by the
  Release workflow, which attaches the result to the release.

## Backup endpoint, verified 2026-12-23

One real `GET /api/oauth/usage` (headers `Authorization: Bearer …`, `anthropic-beta: oauth-2025-04-20`) → 200.

- Windows are top-level objects: `five_hour`, `seven_day` were populated. `seven_day_opus`, `seven_day_sonnet`,
  `seven_day_oauth_apps`, `seven_day_cowork`, `seven_day_omelette` and ~25 code-named keys were `null`.
- Each window: `utilization` (float, **0–100 scale**, e.g. `80.0`), `utilization_precise` (float), `resets_at`
  (**ISO-8601 string with offset**, e.g. `2026-12-24T08:00:00+00:00`), plus `limit_dollars`, `used_dollars`,
  `remaining_dollars`, `locked_reason` (all null here).
- `extra_usage` also has a `utilization` (monthly extra-usage spend %) but **no `resets_at`**; it is not a limit
  window and the parser must not show it. Same for `limits` (a list), `meter`, `spend`, `seven_day_breakdown`.
- `meter` carries server thresholds (`warning` 75, `critical` 90). We keep our own 60/85 from the spec.
- Credentials: `claudeAiOauth.expiresAt` is an int (epoch milliseconds); `subscriptionType` was `team`
  → "Team plan".
- The status line's `rate_limits.*.resets_at` is epoch seconds; the endpoint's is an ISO string. Don't mix them up.
