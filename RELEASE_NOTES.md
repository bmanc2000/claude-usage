# 1.0.5-dev0

## Changed
- The README names the license of Qt (LGPL v3), which the widget uses through PySide6
- `hatch_dynamic_version.py` is now `manage_versions.py`

# 1.0.4

## Added
- Four designs: Sliver, Panels, Dials and Wide, in a dark and a light theme
- A toolbar and menu on hover, and details on hover for each gadget
- Docking to any edge of any display, sliding along it to any place, or floating
- Cache writes, cache reads and new tokens shown apart
- Estimated cost at API list prices, by token type, day and model family. It is not what a plan charges. The price
  table is updated with releases
- The strip can stay behind other windows. On top, it hides while an app on its display is full screen

## Changed
- The widget looks like winfo: a strip of gadgets on glass, with no title bar
- New defaults: `opacity = 0.6` and `blur = true`. Existing settings files keep their values
- `state.json` has a new format. An older one keeps its position and chart range; the strip starts floating, on top
- The database is upgraded to schema version 3, and session logs are read again. After this version has opened the
  database, 1.0.3 and older can't save token usage into it

## Removed
- The title bar, compact view and pin button
- The footer with the data source and age; each limit's details show them now

# 1.0.3

## Added
- One-line installer: `irm https://github.com/bmanc2000/claude-usage/releases/latest/download/install.ps1 | iex`
  installs uv if needed, installs or updates the widget, turns on Start at login, sets the Claude Code status line if
  none is set, and starts the widget. Run it again to update.
- `claude-usage-setup` command: `--autostart`, `--statusline`, and `--uninstall`

# 1.0.2

## Added
- `opacity` setting (0.1–1.0) for a see-through background; text, bars and the chart stay solid
- `blur` setting to blur what is behind the widget (Windows), for a frosted-glass look with `opacity` below 1.0
- `opacity` and `blur` apply as soon as `config.toml` is saved
- Settings added in a newer version are appended to an existing `config.toml`, with their help comments (before any `[table]`)

## Fixed
- A `config.toml` that isn't UTF-8 (for example saved as ANSI with an accented comment) no longer stops the widget; the defaults are used and `widget.log` says why

# 1.0.1

## Added
- A compact view button (⤡) in the title bar; the title bar's tooltip also says double-click switches views
- The Release workflow bumps `main` to the next dev version after a release (patch by default), and a GitHub Release
  shows only its own version's notes

## Fixed
- Limit rows no longer overlap their bars, and the chart is no longer cut off, when new data arrives while the widget is
  on screen
- Section headers, reset times and the chart range buttons use a slightly larger font, and the title bar arrows are
  bigger

# 1.0.0

## Added
- Desktop widget for Windows 11 showing the 5-hour, weekly, and per-model weekly plan limits with reset times
- Token totals for today, 7 days, and 30 days, and a daily chart by model family (7, 30, or 90 days)
- Status line command (`claude-usage-statusline`) that shows context and 5-hour usage and saves the limits
- Backup limit source using the existing Claude Code login, which can be turned off
- Local SQLite history of limits and token counts under `%LOCALAPPDATA%\claude-usage\`
- Stale and reset indicators, compact view, pin, tray icon, optional start at login, single instance
- `task run`, `task install`, and `task check-api`
- A message box when the widget can't start, naming the error and the log file (it runs without a console), also when the Qt libraries themselves won't load
- "Couldn't refresh — see widget.log" in the footer after three failed redraws in a row
- Minimums for the timing settings (raised with a warning in `widget.log`), and 0–100 limits for `warn_pct`/`crit_pct`
- README troubleshooting section, and install for any Windows user with `uv tool install git+https://github.com/bmanc2000/claude-usage`
- Project tooling from a uv + Taskfile cookiecutter template: Taskfile, pre-commit, ruff, pytest, and bump-my-version
- GitHub Actions on Windows: lint, test and build on pull requests and pushes to `main`, and a manual release workflow that attaches the wheel and sdist to a GitHub Release
- MIT license

## Changed
- Start at login runs Windows PowerShell by full path and without `-ExecutionPolicy Bypass`; the settings file's Notepad fallback also runs Notepad by full path
- Code updated to current Python 3.14 idioms, checked by more ruff rule families; `pyproject.toml` uses pytest's native `[tool.pytest]` table and a hatchling version floor; pre-commit hooks updated (ruff 0.17.8)

## Fixed
- The backup source now runs while either the 5-hour or the weekly limit is out of date, even if the status line keeps the other one fresh; it is also checked right at startup
- An old backup error no longer hides the limits' source and age: "backup unavailable" is added to the footer, and only while the backup is needed
- Stale limit rows show their age and a dim percentage; the footer describes the oldest row
- Days that drop out of `stats-cache.json` keep their backfilled totals
- Two launches started at the same moment no longer both open a widget
- Faster daily totals on large histories (database schema version 2 adds an index)
- Decimal `warn_pct`/`crit_pct` values (such as `72.5`) are accepted, and a `config.toml` saved with a UTF-8 BOM is read instead of ignored
- A per-model weekly row the backup source stops returning goes away after the next successful backup call, and no longer keeps the 15-minute backup polling going
- The compact view's footer decides "stale" from the two rows it shows
- The single-instance check is per Windows user, so two users signed in to one PC each get their own widget
- Start at login gives PowerShell 15 seconds, so a hung PowerShell can't freeze the widget
- `Taskfile.yaml` no longer needs `python3` on `PATH`
