# Stop the local PR-SENTINEL server started by start.ps1
$ErrorActionPreference = "Continue"
$RepoRoot = $PSScriptRoot
$PidFile = Join-Path $RepoRoot ".pr-sentinel\server.pid"

if (Test-Path $PidFile) {
  $ServerPid = (Get-Content $PidFile -Raw).Trim()
  if ($ServerPid -match "^\d+$") {
    $Proc = Get-Process -Id ([int]$ServerPid) -ErrorAction SilentlyContinue
    if ($Proc) {
      Stop-Process -Id ([int]$ServerPid) -Force
      Write-Host "Stopped PR-SENTINEL (PID $ServerPid)."
    } else {
      Write-Host "Process $ServerPid is not running."
    }
  }
  Remove-Item $PidFile -Force -ErrorAction SilentlyContinue
} else {
  Write-Host "No PID file found at $PidFile."
}
