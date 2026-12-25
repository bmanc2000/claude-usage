# Claude Usage Widget — Spec

Status: draft for approval · 2026-12-23

## Intent

A small desktop widget for Windows 11 that shows, at a glance, how close the user is to their Claude plan limits (the numbers `/usage` shows in Claude Code), plus token usage history like `/stats`. The limits are the primary need. Usage data is also kept permanently in the user's profile, because Claude Code deletes old session logs.

## Goals

1. **Plan limits, always visible.** The 5-hour session limit and the weekly limit, each with percentage used and reset time. Weekly per-model limits (for example, Opus) when available.
2. **Token usage.** Totals for today, the last 7 days, and the last 30 days, and a daily chart stacked by token type, with 7, 30 and 90-day ranges, in tokens or estimated cost.
3. **Honest freshness.** Every number shows how old it is. Old data is marked stale, never presented as current.
4. **Local history.** All snapshots and per-message token counts go into a local database under `%LOCALAPPDATA%\claude-usage\`, and history survives Claude Code's log cleanup.
5. **Survives Claude Code updates.** Limits come first from the documented status line interface. The undocumented backup source can break without breaking the widget.

## Non-goals

- The Windows 11 Widgets board (Win+W).
- Actual charges. Costs are estimates at API list prices.
- Syncing across machines.
- Tokens from claude.ai chat on the web or in the desktop chat app. Only Claude Code session logs on this PC are counted; the plan limits do include all usage, since the server reports them.
- An installer. Installed with `uv tool install`.

## Anti-goals (failure even if it "works")

- Showing old limit numbers as if current.
- Doing anything to the Claude login other than reading the access token: never refreshing it, writing it, logging it, or sending it anywhere except `api.anthropic.com`.
- Making Claude Code's status line slow or blank, or breaking it when the widget's code has a bug.
- Losing usage history.
- Showing an estimated cost as if it were a bill, or a guess for a model without a known price without saying so.

## What the user sees

Matches winfo, the sibling desktop gadget app, and the approved mockup [winfo-style.html](mockup/winfo-style.html). (The look up to 1.0.3 is in `docs/mockup/widget-mockup.html`.)

**A strip of gadgets on glass**, with no title bar, in one of four designs. They are built in this order:

| Design | Thickness | Gadgets |
|---|---|---|
| Sliver (default) | 64 px | 5-hour, Week, Today, last 14 days |
| Panels | 136 px | the same on separate panes, the days of the chart range |
| Dials | 104 px | the same as rings |
| Wide | 300 px | the full view: limits, a token and cost table, the daily chart with switches for cost or tokens and 7, 30 or 90 days |

The chart of days in Panels, Dials and Wide follows the chosen range of 7, 30 (default) or 90 days. Sliver always shows 14 days.

Weekly per-model limits get a gadget (a row in Wide) after Week when the data has them.

**Colors.** Limit bars are the text color below 60%, amber from 60% and red from 85% (`warn_pct`, `crit_pct`). Token types: new tokens (input and output) in the text color, cache writes orange, cache reads blue, as winfo shows drive writes and reads. Dark and light themes.

**Tokens and cost.** Cache reads, cache writes and new tokens are always shown apart, because they cost very different amounts. **Estimated cost** is in dollars, at Anthropic's API list prices, for Today, 7 days and 30 days, by token type and per day. The daily chart shows cost (default) or tokens. The details say that these are API list prices, not what a subscription charges, and that how plan limits weigh cached tokens is not published.

**Menu on hover.** While the pointer is on the strip a small toolbar appears beside it: move, layer (on top of windows, or behind them), refresh, menu. The menu holds design, theme, dock to, chart by, chart range, open the settings file and hide.

**Details on hover.** Pointing at a gadget opens a flyout: for a limit, the percentage, reset time, source and age; for Today, tokens, share of tokens, estimated cost and share of cost by token type; for a day in the chart, the same for that day, plus tokens and cost by model family.

**Docking.** The strip docks to any edge of any display, or floats:
- Dragging it near an edge docks it there, at the place along the edge where it is dropped. It is not centered.
- A docked strip dragged along its edge slides along it, and stops anywhere, corners included. Near a corner it stays on its own edge until it is pulled away from it.
- While dragging, a bar marks where the strip will land.
- On the top and bottom edges the strip lies flat.
- Its place along the edge is kept as a share of the free length, so it stays sensible when the resolution, scaling or design changes. It is never off screen; when its display is not connected it goes to the main one, and comes back.

**Staleness:** when limit data is over 15 minutes old, its gadget shows an amber dot and a dim percentage, and its details give the age. Panels also show the age in place of the reset time. When a limit's reset time has passed, the percentage is not shown and the gadget says it is waiting for new data. When the backup source fails while it is needed, the details of the limits say so and why.

**Behavior:**
- Remembers design, theme, layer, place, chart measure and range between runs. A state file from an older version keeps its position and range; the strip starts on top of windows.
- While an app is full screen on its display, a strip that is on top of windows hides.
- The tray icon hides and shows the strip. The tray menu has Show, On top of windows (checkbox; the way back for a strip that is behind a maximized window), Refresh, Start at login (checkbox), and Quit.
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

A TOML file at `%LOCALAPPDATA%\claude-usage\config.toml`, created with defaults on first run: backup source on or off (default on), refresh intervals, stale threshold, color thresholds. Open settings file, in the menu, opens this file in the default editor (no settings UI in v1).

## Success

- After any Claude Code update, the main limit rows keep working with no code change.
- The widget's daily token totals equal `/stats` for the same days.
- History keeps growing after Claude Code deletes old logs.
