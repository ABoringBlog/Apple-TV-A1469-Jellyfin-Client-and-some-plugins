# Install the ATV3 Display sender exporter on this Windows host.
# Run in an elevated PowerShell. Example:
#   .\install-display-exporter.ps1 -PublicKey "ssh-ed25519 AAAA... atv3-display" `
#       -SenderDir "C:\Users\you\AppData\Local\ATV3Bridge\DisplaySender"
# The key is bound to a forced command: it can only run the read-only
# exporter, no shell, no forwarding. Existing authorized_keys entries
# are preserved; re-running replaces only this exporter's line.
param(
    [Parameter(Mandatory = $true)][string]$PublicKey,
    [string]$SenderDir = "$env:LOCALAPPDATA\ATV3Bridge\DisplaySender",
    [string]$InstallDir = "$env:USERPROFILE\ATV3Bridge\Display"
)
$ErrorActionPreference = "Stop"
$python = (Get-Command python -ErrorAction Stop).Source
New-Item -ItemType Directory -Force -Path $InstallDir, $SenderDir | Out-Null
Copy-Item (Join-Path $PSScriptRoot "display_exporter.py") $InstallDir -Force
@{ sender_dir = $SenderDir } | ConvertTo-Json |
    Set-Content -Encoding ascii (Join-Path $InstallDir "display_exporter.json")
$exporter = Join-Path $InstallDir "display_exporter.py"
$line = 'command="{0} {1}",no-pty,no-port-forwarding,no-agent-forwarding,no-X11-forwarding {2}' -f $python, $exporter, $PublicKey.Trim()
$isAdmin = ([Security.Principal.WindowsPrincipal]::new(
    [Security.Principal.WindowsIdentity]::GetCurrent())).IsInRole(
    [Security.Principal.WindowsBuiltInRole]::Administrator)
if ($isAdmin) {
    $authFile = "$env:ProgramData\ssh\administrators_authorized_keys"
} else {
    $sshDir = Join-Path $env:USERPROFILE ".ssh"
    New-Item -ItemType Directory -Force -Path $sshDir | Out-Null
    $authFile = Join-Path $sshDir "authorized_keys"
}
$existing = @()
if (Test-Path $authFile) {
    $existing = Get-Content $authFile |
        Where-Object { $_ -notmatch "display_exporter\.py" }
}
Set-Content -Encoding ascii -Path $authFile -Value (@($existing) + $line)
if ($isAdmin) {
    icacls $authFile /inheritance:r /grant "Administrators:F" /grant "SYSTEM:F" | Out-Null
}
Write-Host "Exporter installed: $exporter"
Write-Host "Sender directory:   $SenderDir"
Write-Host "Authorized keys:    $authFile (forced command, read-only)"
Write-Host "Next: on the Bridge host, seed known_hosts for this machine and set"
Write-Host "win/winUser/winKey/winPort/known in the Bridge config (see DISPLAY-EXPORTER.md)."
