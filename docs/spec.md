# Claude Usage Widget — Spec

Status: draft for approval · 2026-12-23

## Intent

A small desktop widget for Windows 11 that shows, at a glance, how close the user is to their Claude plan limits (the numbers `/usage` shows in Claude Code), plus token usage history like `/stats`. The limits are the primary need. Usage data is also kept permanently in the user's profile, because Claude Code deletes old session logs.

## Goals

1. **Plan limits, always visible.** The 5-hour session limit and the weekly limit, each with percentage used and reset time. Weekly per-model limits (for example, Opus) when available.
2. **Token usage.** Totals for today, the last 7 days, and the last 30 days, and a daily chart stacked by model family, with 7, 30 and 90-day ranges.
3. **Honest freshness.** Every number shows how old it is. Old data is marked stale, never presented as current.
4. **Local history.** All snapshots and per-message token counts go into a local database under `%LOCALAPPDATA%\claude-usage\`, and history survives Claude Code's log cleanup.
5. **Survives Claude Code updates.** Limits come first from the documented status line interface. The undocumented backup source can break without breaking the widget.

## Non-goals

- The Windows 11 Widgets board (Win+W).
- Dollar cost estimates.
- Syncing across machines.
- Tokens from claude.ai chat on the web or in the desktop chat app. Only Claude Code session logs on this PC are counted; the plan limits do include all usage, since the server reports them.
- An installer. Installed with `uv tool install`.

## Anti-goals (failure even if it "works")

- Showing old limit numbers as if current.
- Doing anything to the Claude login other than reading the access token: never refreshing it, writing it, logging it, or sending it anywhere except `api.anthropic.com`.
- Making Claude Code's status line slow or blank, or breaking it when the widget's code has a bug.
- Losing usage history.

## What the user sees

Matches the approved mockup (`docs/mockup/widget-mockup.html`).

**Full view** (about 340 px wide, dark):
- Title bar: "Claude usage", pin (always on top), refresh, settings, close. Drag the title bar to move.
- **Plan limits:** "Current session (5-hour)", "Weekly · all models", and one row per weekly per-model limit present in the data (such as "Weekly · Opus"). Each row has a percentage, a bar colored green below 60%, yellow below 85% and red from 85%, and "Resets in 2h 14m · 11:32 AM", or "Resets Mon 9:00 AM" when more than 24 hours away. The plan name (such as "Max plan") goes in the section header when known.
- **Tokens:** three tiles: Today, 7 days, 30 days (compact format: 12.3K, 4.5M, 1.2B).
- **Daily tokens chart:** stacked bars by model family (Opus, Sonnet, Haiku, Fable, Other), with a range switch for 7d, 30d and 90d (default 30d). Hovering over a bar shows the date, the total, and the split by token type.
- **Footer:** where the limits came from and how old they are ("Limits from status line · 3 min ago"), and when tokens were last read.

**Compact view:** the 5-hour and weekly rows only. Double-clicking the title bar switches views.

**Staleness:** a green dot when limit data is under 15 minutes old, a yellow "stale · 47 min" dot when older, and when a limit's reset time has passed, that row shows "reset — waiting for new data" instead of the old percentage. A stale row also shows its age ("47 min old") and a dim percentage, and the footer gives the age of the oldest row. If the backup source fails while it is needed (a core row is stale or empty, or the failure is recent), the footer adds "backup unavailable" after the limits' source and age, with the reason on hover.

**Behavior:**
- Remembers position, size, view, and pin state between runs.
- Close hides the widget to a tray icon. The tray menu has Show, Refresh, Start at login (checkbox), and Quit.
- Refreshes on its own (see the architecture doc for timings) and on the refresh button.
- Start at login is off by default and can be turned on from the tray menu.

## Data sources

| Data | Source | Stability |
|---|---|---|
| Limits (main) | Claude Code status line input: `rate_limits.five_hour`, `rate_limits.seven_day` | Documented |
| Limits (backup, plus per-model weekly) | `GET https://api.anthropic.com/api/oauth/usage` using the existing Claude login | Undocumented; may break on updates |
| Tokens (current) | `~\.claude\projects\**\*.jsonl` session logs | Undocumented format, but stable for a long time |
| Tokens (older history) | `~\.claude\stats-cache.json` `dailyModelTokens` | Undocumented; one-time backfill |

The status line only reports while a Claude Code session is open. The backup fills gaps when no session is running.

## Status line

The widget's command replaces the current inline PowerShell status line. It keeps the current display (`Opus 5.5 ███░░░░░░░ 34%`) and adds the 5-hour limit: `Opus 5.5 ███░░░░░░░ 34% · 5h 23%`. If the widget's code throws, the status line still prints the model and context part.

## Settings

A TOML file at `%LOCALAPPDATA%\claude-usage\config.toml`, created with defaults on first run: backup source on or off (default on), refresh intervals, stale threshold, color thresholds. The settings button opens this file in the default editor (no settings UI in v1).

## Success

- After any Claude Code update, the main limit rows keep working with no code change.
- The widget's daily token totals equal `/stats` for the same days.
- History keeps growing after Claude Code deletes old logs.
