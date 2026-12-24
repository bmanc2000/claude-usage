"""The one-line installer, ``scripts/install.ps1``: it must parse in Windows PowerShell 5.1."""

import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "install.ps1"


def test_version_placeholder_is_there_for_the_release_workflow():
    text = SCRIPT.read_text(encoding="utf-8")
    assert text.count("'__VERSION__'") == 1
    assert "ExecutionPolicy" not in text


@pytest.mark.skipif(sys.platform != "win32", reason="Windows PowerShell only")
def test_script_parses_in_windows_powershell(tmp_path):
    rendered = tmp_path / "install.ps1"
    rendered.write_text(SCRIPT.read_text(encoding="utf-8").replace("__VERSION__", "9.9.9"), encoding="utf-8")
    powershell = Path(r"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe")
    check = (
        "$errors = $null; "
        f"[void][System.Management.Automation.Language.Parser]::ParseFile('{rendered}', [ref]$null, [ref]$errors); "
        "if ($errors) { $errors | ForEach-Object { $_.Message }; exit 1 }"
    )
    result = subprocess.run(
        [str(powershell), "-NoProfile", "-NonInteractive", "-Command", check],
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )
    assert result.returncode == 0, result.stdout + result.stderr


def test_no_global_stop_preference():
    """Windows PowerShell 5.1 turns native stderr into fatal errors under a global 'Stop'."""
    code = [line.split("#")[0] for line in SCRIPT.read_text(encoding="utf-8").splitlines()]
    assert not any("$ErrorActionPreference" in line for line in code)
