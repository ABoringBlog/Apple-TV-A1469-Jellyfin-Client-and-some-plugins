# ATV3 Universal Bridge - Windows install
# Prereqs: Python 3.12+, ffmpeg (ffplay), Node.js, OpenSSH client.
# Uses what is already installed; winget only fills the gaps, then Python
# deps, then starts the supervisor. Safe to re-run.
$ErrorActionPreference = "Continue"
Set-Location (Split-Path $PSScriptRoot -Parent)

# winget is often missing from PATH in SSH / non-interactive sessions even
# though the app-execution alias exists under WindowsApps.
$winget = Get-Command winget -ErrorAction SilentlyContinue
if (-not $winget) {
  $alias = Join-Path $env:LOCALAPPDATA "Microsoft\WindowsApps\winget.exe"
  if (Test-Path $alias) { $winget = $alias }
}
function Install-IfMissing($command, $id) {
  if (Get-Command $command -ErrorAction SilentlyContinue) {
    Write-Host "$command already installed, skipping"
  } elseif ($winget) {
    & $winget install -e --id $id --accept-source-agreements --accept-package-agreements
    # Pick up PATH entries the installer just added, without a new shell.
    $env:Path = [Environment]::GetEnvironmentVariable("Path", "Machine") + ";" +
                [Environment]::GetEnvironmentVariable("Path", "User")
  } else {
    Write-Warning "$command missing and winget unavailable; install $id manually"
  }
}
Install-IfMissing python Python.Python.3.12
Install-IfMissing ffmpeg Gyan.FFmpeg
Install-IfMissing node   OpenJS.NodeJS.LTS

foreach ($tool in "python", "ffmpeg", "ffplay", "node", "ssh") {
  $found = Get-Command $tool -ErrorAction SilentlyContinue
  if ($found) { Write-Host "$tool -> $($found.Source)" }
  else { Write-Warning "$tool not found on PATH" }
}

python -m pip install -r requirements.txt
if (Test-Path "Services\Node\api\package.json") { Push-Location "Services\Node\api"; npm ci --omit=dev --ignore-scripts; Pop-Location }
if ($LASTEXITCODE -ne 0) { Write-Warning "pip install failed ($LASTEXITCODE)" }

$state = Join-Path $env:LOCALAPPDATA "atv3-bridge"
New-Item -ItemType Directory -Force $state | Out-Null
$env:ATV3_BRIDGE_STATE = $state
$env:PYTHONUTF8 = "1"
Write-Host "Config UI: http://127.0.0.1:18765"
Write-Host "Note: Jellyfin Server module on Windows = use existing Jellyfin server"
Write-Host "(install Jellyfin for Windows separately), fill server/token/mapping."
python linux\supervisor.py
