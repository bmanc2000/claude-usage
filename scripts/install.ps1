# claude-usage installer: installs or updates the widget for the current Windows user.
#
#   irm https://github.com/bmanc2000/claude-usage/releases/latest/download/install.ps1 | iex
#
# Run it again to update. The Release workflow replaces __VERSION__ with the release's version, so each
# release's script installs that release. Everything runs inside a script block, so nothing it sets leaks
# into your PowerShell session.
& {
    # No global $ErrorActionPreference = 'Stop': in Windows PowerShell 5.1 it turns any stderr line from a
    # native program (uv prints progress there) into a fatal error. Native exit codes are checked instead.
    $Version = '__VERSION__'
    $Wheel = "https://github.com/bmanc2000/claude-usage/releases/download/v$Version/claude_usage-$Version-py3-none-any.whl"

    Write-Host "Installing claude-usage $Version"

    # 1. uv: install it if missing (Astral's official installer), then make it usable in this session.
    if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
        Write-Host 'uv was not found; installing it from https://astral.sh/uv'
        Invoke-RestMethod https://astral.sh/uv/install.ps1 -ErrorAction Stop | Invoke-Expression
        $env:Path = "$env:USERPROFILE\.local\bin;$env:Path"
        if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
            throw 'uv was installed but could not be found; open a new terminal and run this command again'
        }
    }

    # 2. A running widget locks its .exe, so close it first.
    $running = Get-Process claude-usage -ErrorAction SilentlyContinue
    if ($running) {
        Write-Host 'Closing the running widget'
        $running | Stop-Process -Force -ErrorAction Stop
        Start-Sleep -Seconds 1
    }

    # 3. Install or update (uv downloads Python 3.14 if needed).
    uv tool install --reinstall --python 3.14 $Wheel
    if ($LASTEXITCODE -ne 0) { throw 'uv tool install failed (see the messages above)' }
    uv tool update-shell *> $null  # puts uv's tool folder on PATH for new terminals; fine if already there
    $bin = "$(uv tool dir --bin)".Trim()
    if ($LASTEXITCODE -ne 0 -or -not $bin) { throw 'Could not find where uv installed the commands' }

    # 4. Start at login, and the Claude Code status line (only if none is set; a backup is kept).
    & (Join-Path $bin 'claude-usage-setup.exe') --autostart --statusline
    if ($LASTEXITCODE -ne 0) { Write-Host 'Turn on Start at login from the tray menu instead.' }

    # 5. Start the widget.
    Start-Process (Join-Path $bin 'claude-usage.exe')
    Write-Host ''
    Write-Host "Done. claude-usage $Version is running (see the tray) and starts when you sign in."
    Write-Host 'To update later, run the same command again.'
}
