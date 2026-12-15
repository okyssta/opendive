# OpenDive installer (Windows, PowerShell)
#
#   .\scripts\install.ps1              # core + real desktop (pyautogui)
#   .\scripts\install.ps1 -Voice       # also install local speech-to-text
#
# Creates a private venv in %LOCALAPPDATA%\OpenDive\venv, installs
# OpenDive, and adds %LOCALAPPDATA%\OpenDive to the user PATH.
param(
  [switch]$Voice
)
$ErrorActionPreference = "Stop"
$Here = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
$Root = Join-Path $env:LOCALAPPDATA "OpenDive"
$Venv = Join-Path $Root "venv"
$Extras = "real-desktop"
if ($Voice) { $Extras = "$Extras,voice" }

$Py = Get-Command py -ErrorAction SilentlyContinue
if ($Py) { $Python = "py"; $PyArgs = @("-3") } else { $Python = "python"; $PyArgs = @() }
& $Python @PyArgs -c "import sys; sys.exit(0 if sys.version_info >= (3,10) else 1)"
if ($LASTEXITCODE -ne 0) { throw "OpenDive needs Python 3.10 or newer." }

Write-Host "-> creating venv at $Venv"
New-Item -ItemType Directory -Force -Path $Root | Out-Null
& $Python @PyArgs -m venv $Venv
$VenvPy = Join-Path $Venv "Scripts\python.exe"
& $VenvPy -m pip install --quiet --upgrade pip
Write-Host "-> installing opendive[$Extras] from $Here"
& $VenvPy -m pip install --quiet --upgrade "$Here[$Extras]"

$UserPath = [Environment]::GetEnvironmentVariable("Path", "User")
if ($UserPath -notlike "*$Root*") {
  [Environment]::SetEnvironmentVariable("Path", "$Root;$UserPath", "User")
  Write-Host "note: added $Root to your user PATH (reopen your terminal)"
}

$OpendiveExe = Join-Path $Venv "Scripts\opendive.exe"
& $OpendiveExe install

Write-Host ""
Write-Host "OpenDive installed."
Write-Host "  run:   $OpendiveExe app"
Write-Host "  dock:  $OpendiveExe dock"
Write-Host "  voice: $OpendiveExe voice status"
