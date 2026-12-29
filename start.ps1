# Start PR-SENTINEL locally on http://127.0.0.1:8000
param(
  [string]$BindHost = "127.0.0.1",
  [int]$Port = 8000,
  [switch]$NoBrowser
)

$ErrorActionPreference = "Stop"
$RepoRoot = $PSScriptRoot
Set-Location $RepoRoot

function Resolve-Python {
  $venv = Join-Path $RepoRoot ".venv\Scripts\python.exe"
  if (Test-Path $venv) { return $venv }
  $localPy = Join-Path $env:LOCALAPPDATA "Python\bin\python.exe"
  if (Test-Path $localPy) { return $localPy }
  $cmd = Get-Command python -ErrorAction SilentlyContinue
  if ($cmd -and $cmd.Source -notmatch "WindowsApps") { return $cmd.Source }
  throw "Python 3.11+ not found. Run .\setup.ps1 or install Python 3.11+."
}

$Py = Resolve-Python
$env:PYTHONPATH = Join-Path $RepoRoot "src"
if (-not (Test-Path (Join-Path $RepoRoot "src\pr_sentinel\server\static\index.html"))) {
  Write-Host "Frontend build missing; building web/ ..."
  Push-Location (Join-Path $RepoRoot "web")
  try {
    npm run build
    if ($LASTEXITCODE -ne 0) { throw "Frontend build failed." }
  } finally {
    Pop-Location
  }
}

$PidFile = Join-Path $RepoRoot ".pr-sentinel\server.pid"
New-Item -ItemType Directory -Force -Path (Split-Path $PidFile) | Out-Null

$Url = "http://${BindHost}:${Port}"
try {
  $Existing = Invoke-RestMethod -Uri "$Url/api/v1/health" -TimeoutSec 1
  if ($Existing.status -eq "ok") {
    Write-Host "PR-SENTINEL is already running at $Url"
    if (-not $NoBrowser) { Start-Process $Url }
    exit 0
  }
} catch {
  # port is free
}

Write-Host "Starting PR-SENTINEL with $Py at $Url ..."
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

