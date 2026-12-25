# Claude Usage

Desktop widget for Claude plan limits and token usage

## Using Claude Usage

Claude Usage is a small Windows desktop widget that shows how close you are to your Claude plan limits (the numbers
`/usage` shows in Claude Code) and your token usage history. Token counts come from Claude Code's files on this PC: the
session logs, plus `stats-cache.json` for older days with no logs (those days have no split by token type). The plan
limits include all your usage, because the server reports them.

It is a strip of gadgets on glass that docks to an edge of the screen. It also shows what your tokens would cost at
Anthropic's API list prices.

<img src="docs/images/sliver.png" width="112" alt="The Sliver design, with sample data"> <img src="docs/images/panels.png" width="184" alt="The Panels design, with sample data"> <img src="docs/images/dials.png" width="152" alt="The Dials design, with sample data"> <img src="docs/images/wide.png" width="348" alt="The Wide design, with sample data">

Sliver, Panels, Dials and Wide, all in the dark theme with sample data.

### Install

You need Windows 10 or 11 and [Claude Code](https://docs.claude.com/en/docs/claude-code/overview), signed in with a
Claude Pro, Max, or Team plan. The widget reads Claude Code's files in `%USERPROFILE%\.claude\` (or
`CLAUDE_CONFIG_DIR`).

In PowerShell, run:

```powershell
irm https://github.com/bmanc2000/claude-usage/releases/latest/download/install.ps1 | iex
```

The [installer](scripts/install.ps1) installs or updates the widget for your Windows user:

1. If [uv](https://docs.astral.sh/uv/) is missing, it installs it with Astral's official installer (from astral.sh).
   uv then downloads Python 3.14 if needed.
2. It closes a running widget, then installs the release's wheel with `uv tool install`.
3. It turns on **Start at login**, and sets Claude Code's status line to `claude-usage-statusline` if you have no status
   line yet (a copy of `settings.json` is kept as `settings.json.bak-claude-usage`). If you already have one, it is
   left alone and the installer tells you how to switch.
4. It starts the widget; look for it in the tray.

**To update**, run the same command again. It always installs the newest release, and Start at login and your settings
carry over.

This installs three commands: `claude-usage` (the widget), `claude-usage-statusline`, and `claude-usage-setup`
(`--autostart`, `--statusline`, `--uninstall`; the installer runs it for you).

Other ways to install, if you already have uv:

```powershell
# A specific release (replace 1.0.3 with the version you want)
uv tool install --python 3.14 https://github.com/bmanc2000/claude-usage/releases/download/v1.0.3/claude_usage-1.0.3-py3-none-any.whl
# The latest code from main (also needs Git for Windows: https://git-scm.com/download/win)
uv tool install --python 3.14 git+https://github.com/bmanc2000/claude-usage
```

Then run `claude-usage-setup --autostart --statusline` and start `claude-usage`. From a clone of this repo (with
[Task](https://taskfile.dev/) installed), `task install` installs the commands and `task run` runs the widget straight
from the repo. With these, quit the widget (tray menu, Quit) before updating, because Windows locks
`claude-usage.exe` while it runs, and add `--reinstall` to the install command.

### Set up the status line

The status line is the documented way Claude Code reports your limits, so it is the main source of the 5-hour and weekly
numbers. Back up `~/.claude/settings.json` (for example to `settings.json.bak-claude-usage`), then add this entry,
replacing any `statusLine` entry already there:

```json
"statusLine": {"type": "command", "command": "claude-usage-statusline"}
```

In a new Claude Code session the line looks like this:

```
Opus 5.5 ███░░░░░░░ 34% · 5h 23%
```

It shows the model, how full the context window is, and how much of the 5-hour limit is used (left out when Claude Code
does not provide it). Each refresh also saves the limits for the widget.

### Where the limit numbers come from

1. **The status line** (documented). It reports only while a Claude Code session is open.
2. **The backup source**: an undocumented Anthropic endpoint (`https://api.anthropic.com/api/oauth/usage`), called with
   your existing Claude Code login. It is used when status line data is old, when you click refresh, and to keep
   per-model weekly rows (such as "Weekly · Opus") current, which only it provides. The access token is only read and
   sent to that endpoint; it is never refreshed, written, or logged. Because the endpoint is undocumented, it can stop
   working at any time; status line data keeps working.

To turn the backup source off, set `backup_source = false` in the settings file and restart the widget.

`task check-api` calls the endpoint once and prints the parsed limit windows, never the token. It does so even when
`backup_source = false`.

### Where your data is

Everything is in `%LOCALAPPDATA%\claude-usage\`:

| File | Contents |
|---|---|
| `usage.db` | SQLite database: limit snapshots and token counts (`usage.db-wal` and `usage.db-shm` may sit beside it) |
| `config.toml` | Your settings, created with defaults the first time the widget runs |
| `widget.log` | Log file, rotated at 1 MB with three old copies |
| `state.json` | What you choose in the widget: design, theme, layer, display, edge and place along it (or floating position), chart measure and range |

This is the local, not roaming, app data folder, so it is never synced; syncing an open SQLite file can corrupt it.
History stays in the database after Claude Code deletes old session logs.

### Settings

**Open settings file** in the widget's menu opens `config.toml` in the app associated with `.toml` files, or in
Notepad if there is none. `opacity`
and `blur` apply as soon as you save; other changes take effect after you restart the widget (tray menu, Quit).
Settings added in a newer version are appended to your file, with their help comments, the next time it is read. A
value of the wrong type is ignored and the default is used. The file may be saved as UTF-8 with or without a BOM.
A value below its minimum is raised to the minimum, and a percentage outside 0–100 is brought into that range; both are
noted in `widget.log`. If `warn_pct` ends up above `crit_pct`, both go back to their defaults.

| Key | Default | Minimum | Meaning |
|---|---|---|---|
| `backup_source` | `true` | — | Ask Anthropic directly for limits when the status line data is old |
| `ingest_interval_s` | `60` | `10` | Seconds between scans of Claude Code's session logs |
| `backup_interval_s` | `300` | `60` | Seconds between backup calls while status line data is older than `statusline_fresh_s` |
| `backup_model_interval_s` | `900` | `60` | Seconds between backup calls while per-model weekly rows are shown |
| `statusline_fresh_s` | `600` | `60` | Status line data younger than this many seconds counts as fresh |
| `stale_after_s` | `900` | `60` | Limit data older than this many seconds is marked stale |
| `warn_pct` | `60.0` | `0` | Bars turn amber at this percentage (at most 100, and at most `crit_pct`); decimals allowed |
| `crit_pct` | `85.0` | `0` | Bars turn red at this percentage (at most 100); decimals allowed |
| `opacity` | `0.6` | `0.1` | Opacity of the glass, up to `1.0` (solid). Text, bars and charts stay solid |
| `blur` | `true` | — | Blur what is behind the glass (Windows 11). Visible only when `opacity` is below `1.0` |

The defaults for `opacity` and `blur` changed in 1.0.4. A settings file that already has these keys keeps its values;
for the new look set `opacity = 0.6` and `blur = true`. The toolbar and the details are never more see-through than
0.8, so their text stays readable. Where Windows does not blur (Windows 10, or transparency effects turned off), the
glass is tinted more strongly.

### Using the widget

**Designs.** Pick one in the menu, under **Design**. Each comes in a dark and a light theme.

| Design | Shows |
|---|---|
| Sliver (default) | A narrow strip: the 5-hour and weekly limits, today's cost and tokens, and the last 14 days |
| Panels | The same on separate panes, with a taller chart of the last 7, 30 or 90 days |
| Dials | The limits and today as rings, and the chart |
| Wide | Limits with reset times, a table of tokens and estimated cost for today, 7 and 30 days, and the chart with its switches |

Weekly per-model limits (such as "Opus") are added after the weekly limit when the data has them. If the strip is too
long for the screen, it shrinks to 75% and then leaves gadgets out from the end.

**Toolbar and menu.** Point at the strip and a small toolbar appears beside it:

- **Grip**: drag it to move the strip.
- **Layer**: keep the strip on top of other windows, or behind them. On top, it hides while an app on its display is
  full screen.
- **Refresh**: read the logs and, if enabled, call the backup source.
- **Menu**: design, theme, dock to (left, right, top, bottom, float), chart by (estimated cost or tokens), chart range,
  open the settings file, and hide.

**Details.** Point at a gadget for details. A limit shows its percentage, reset time, source and age. Today shows tokens
and estimated cost by token type. A day in a chart shows the same for that day, and by model family if more than one was
used.

**Docking and sliding.** Drag the strip, by itself or by the grip. Near an edge of any display it docks where you drop
it; a bar shows where it will land. Drag a docked strip along its edge to slide it anywhere, corners included. On the
top and bottom edges it lies flat. Away from the edges it floats. Its place is remembered, also when the resolution or
scaling changes. If its display is disconnected, it moves to the main one and comes back later.

<img src="docs/images/panels-flat.png" width="610" alt="The Panels design lying flat, as on the top or bottom edge, with sample data">

**Tray.** The tray icon hides and shows the strip. The tray menu has Show, On top of windows, Refresh, Start at
login (off by default), and Quit. If the strip is behind a maximized window, **On top of windows** brings it back.

**Stale data.** When limit data is older than 15 minutes (`stale_after_s`), the limit gets an amber dot and a dim
percentage, and its details show the age. After a limit's reset time has passed, it waits for new data instead of
showing the old percentage. If the backup source fails while it is needed, the limit's details say so and why.

**"Couldn't refresh — see widget.log"** in a limit's details, with amber dots on the limits, means the widget failed to
read its database three times in a row, for example because `usage.db` is damaged. The numbers are from the last good
read, and `widget.log` has the error. To start over, quit the widget and move `usage.db` (with `usage.db-wal` and
`usage.db-shm`) out of the data folder; Claude Code's files are read again on the next start, but history they no
longer hold is lost.

### Cached tokens and estimated cost

Tokens are shown in three groups, because they cost very different amounts: new tokens (input and output, white in the
dark theme), cache writes (orange) and cache reads (blue). Cache reads are usually most of the tokens and a much smaller
part of the cost.

**Estimated cost** is what the tokens would cost at Anthropic's
[API list prices](https://platform.claude.com/docs/en/about-claude/pricing). It is not what a subscription plan charges,
and how plan limits count cached tokens is not published.

- The price table is part of the app and is updated with releases.
- A model that is not in the table but belongs to a known family is priced like that family's newest model, and the
  details say so. Other unknown models have no cost.
- Older days known only from `stats-cache.json` have no token types, so no cost.
- Web search fees, batch discounts and regional surcharges are not included.

### Troubleshooting

- **A "Claude usage" message box says the widget couldn't start.** It names the error and the log file. The full
  details are in `%LOCALAPPDATA%\claude-usage\widget.log` (older copies are `widget.log.1` to `widget.log.3`). Common
  causes are a broken install (for example the Qt libraries won't load: quit any running widget and reinstall, see
  [Install](#install)) or a data folder you can't write to. The widget exits after you close the box.
- **Nothing appears when you start it.** A widget may already be running, hidden to the tray: a second launch only shows
  the first one. Look for the tray icon (it may be in the overflow area, ^).
- **Start at login doesn't stay checked.** Turning it on creates `Claude usage.lnk` in your Startup folder
  (`shell:startup`) with Windows PowerShell (`%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe`, no special
  flags). If that is blocked, the reason is in `widget.log`; you can also create the shortcut by hand, pointing at
  `claude-usage.exe` (`where claude-usage` shows its path).
- **Installing or updating fails with "Access is denied" or "file in use".** Quit the widget first (tray menu, Quit).

### Uninstall

```powershell
claude-usage-setup --uninstall
uv tool uninstall claude-usage
```

The first command closes the widget, turns off Start at login, and removes the status line entry if it is
`claude-usage-statusline` (your backup stays in `~/.claude/settings.json.bak-claude-usage`). Delete
`%LOCALAPPDATA%\claude-usage\` too if you do not want to keep your history.

## Developing in This Repo

- [Prerequisites](#prerequisites)
- [Available Taskfile Commands](#available-taskfile-commands)
- [Development Workflow](#development-workflow)
- [Releases](#releases)
- [Version Management](#version-management)

### Prerequisites

- [uv](https://docs.astral.sh/uv/) for Python, the virtual environment, and dependencies.
- [Task](https://taskfile.dev/) to run the commands below.
- [pre-commit](https://pre-commit.com/). It is a dev dependency, and `task dependencies` installs the git hooks.
- Optionally the [GitHub CLI](https://cli.github.com/) (`gh`) for `task gh:release`.

Run `task dependencies` once after cloning.

### Available Taskfile Commands

The details of each command are in [`Taskfile.yaml`](./Taskfile.yaml).

**Default task**
- **`task`** or **`task default`** or **`task --list`**: Show available tasks

**Build tasks**
- **`task dependencies`**: Sync the project - create the venv, install dependencies and the pre-commit hooks
- **`task update-dependencies`**: Upgrade the locked dependencies (`uv lock --upgrade`)
- **`task lint`**: Run linter (ruff check)
- **`task format`**: Run code formatter (ruff format)
- **`task tidy`**: Run the formatter, then the linter
- **`task test`**: Run tests using pytest
- **`task build`**: Build the wheel and sdist into `dist/` (runs lint and test first)
- **`task pre-commit`**: Run pre-commit hooks on all files
- **`task clean`**: Clean the project (remove build artifacts, cache files, etc.)

**Widget tasks**
- **`task run`**: Start the widget from the repo
- **`task install`**: Install `claude-usage` and `claude-usage-statusline` as uv tools
- **`task check-api`**: Call the backup usage endpoint once and print the parsed limit windows (never the token)

**Project info tasks**
- **`task get-commit-messages`**: Get commit messages since the last main branch (useful for release notes)
- **`task get-version`**: Get the current version of the project
- **`task get-module-name`**: Get the module name (project name)

**Version management tasks**
- **`task bump-version:dev-to-prod`**: Increment to next release version - X.Y.Z-devN -> X.Y.Z
- **`task bump-version:dev-to-nextdev`**: Increment to next dev version - X.Y.Z-devN -> X.Y.Z-devN+1
- **`task bump-version:prod-to-dev`**: Increment to next dev version from a release version - X.Y.Z -> X.Y.Z+1-dev0. Use optional arg `part=(major/minor)` to bump a major or minor instead of patch component.
- **`task bump-version:custom part=(major|minor|patch)`**: Custom version bump, with *required* arg `part`. Bump version has rules about order of bumps. See the comments at the bottom of [`.bumpversion.toml`](.bumpversion.toml) for more details.

**Release task (GitHub CLI)**
- **`task gh:release`**: Run the [`Release`](.github/workflows/release.yml) workflow on `main`. Requires the PR to be merged to `main` first.

### Development Workflow

This assumes you have cloned the repo and are up to date on the `main` branch.

1. Create a branch for local development, and make sure the version is a **dev** version (see
   [Version Management](#version-management)).
    ```bash
    git checkout -b feature/<branch-name>
    ```

2. Make changes and commit them. The pre-commit hooks run ruff and a few file checks. Pull requests and pushes to
   `main` run the [`Lint-Test-Build`](.github/workflows/lint-test-build.yml) workflow on Windows.

3. When the changes are ready for a PR:
    - Add your changes to the top section of [RELEASE_NOTES.md](RELEASE_NOTES.md) (headed with the current dev
      version). That section becomes the GitHub Release notes.
    - Push the branch and create a PR.
    - Before a release, run `task bump-version:dev-to-prod` and commit. It sets the release version and retitles the
      top section of `RELEASE_NOTES.md` to match.
    - Merge the PR.

### Releases

The [`Release`](.github/workflows/release.yml) workflow runs on `main` only and only when started by hand. It refuses a
dev version, runs `task build`, then creates the tag `v<version>` and a GitHub Release with the wheel and sdist from
`dist/` attached and the top section of `RELEASE_NOTES.md` as its notes. Then it bumps `main` to the next dev version
(patch by default, so `1.0.1` is followed by `1.0.2-dev0`; choose minor, major or none when you start it), adds an
empty section for that version to `RELEASE_NOTES.md`, and pushes the commit to `main`. Pull `main` afterwards. Start it
in either way:

- In the GitHub UI: open the workflow under the repo's **Actions** tab, click **Run workflow**, keep the branch `main`,
  and click the green **Run workflow** button.
- From a clone, with the GitHub CLI installed:

    ```bash
    task gh:release
    ```

### Version Management

Use the Taskfile commands for version management. This is the simple workflow, so it skips the release candidate (rc) versions.

#### Prepare next development version after a release

The Release workflow does this for you. To do it by hand (it also adds a `RELEASE_NOTES.md` section):

```bash
# X.Y.Z -> X.Y.Z+1-dev0 - Bump patch
task bump-version:prod-to-dev
# or
task bump-version:prod-to-dev part=patch

# X.Y.Z -> X.Y+1.0-dev0 - Bump minor
task bump-version:prod-to-dev part=minor

# X.Y.Z -> X+1.0.0-dev0 - Bump major
task bump-version:prod-to-dev part=major
```

#### Increment a dev version

```bash
# X.Y.Z-devN -> X.Y.Z-devN+1
task bump-version:dev-to-nextdev
```

#### Prepare for **release**

```bash
# X.Y.Z-devN -> X.Y.Z
task bump-version:dev-to-prod
```

Note - if you get any errors with the manual version management, directly reset the values in [`.bumpversion.toml`](.bumpversion.toml), [`manage_versions.py`](manage_versions.py) and [`claude_usage/version.py`](claude_usage/version.py).

## Authors

- Basu Chaudhuri

## License

MIT — see [LICENSE](LICENSE).

The widget is drawn with [Qt](https://www.qt.io/) through [PySide6](https://doc.qt.io/qtforpython-6/) (Qt for Python),
which is used under the [GNU LGPL v3](https://www.gnu.org/licenses/lgpl-3.0.html). It is not part of this repository or
of the wheel: uv downloads the unmodified `pyside6-essentials` and `shiboken6` packages from PyPI when claude-usage is
installed. They stay separate packages that you can replace with another build. Their source is at
[code.qt.io](https://code.qt.io/cgit/pyside/pyside-setup.git/).
