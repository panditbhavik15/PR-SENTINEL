# Start PR-SENTINEL locally on http://127.0.0.1:8000
param(
  [string]$BindHost = "127.0.0.1",
  [int]$Port = 8000,
  [switch]$NoBrowser
)

$ErrorActionPreference = "Stop"
$RepoRoot = $PSScriptRoot
Set-Location $RepoRoot

$VenvPy = Join-Path $RepoRoot ".venv\Scripts\python.exe"
$Py = if (Test-Path $VenvPy) { $VenvPy } else { "python" }
$PidFile = Join-Path $RepoRoot ".pr-sentinel\server.pid"
New-Item -ItemType Directory -Force -Path (Split-Path $PidFile) | Out-Null

$Url = "http://${BindHost}:${Port}"
Write-Host "Starting PR-SENTINEL at $Url ..."
$Proc = Start-Process -FilePath $Py `
  -ArgumentList @("-m", "pr_sentinel.cli.main", "serve", "--host", $BindHost, "--port", "$Port") `
  -WorkingDirectory $RepoRoot `
  -PassThru
$Proc.Id | Set-Content -Path $PidFile -Encoding ascii

$Ready = $false
for ($i = 0; $i -lt 30; $i++) {
  Start-Sleep -Milliseconds 500
  try {
    $Resp = Invoke-RestMethod -Uri "$Url/api/v1/health" -TimeoutSec 2
    if ($Resp.status -eq "ok") {
      $Ready = $true
      break
    }
  } catch {
    # server still starting
  }
}

if (-not $Ready) {
  Write-Warning "Server did not respond to $Url/api/v1/health within 15s (PID $($Proc.Id))."
  exit 1
}

Write-Host "PR-SENTINEL is running at $Url (PID $($Proc.Id)). Stop with: .\stop.ps1"
if (-not $NoBrowser) {
  Start-Process $Url
}
