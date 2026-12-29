# One-step Windows setup for PR-SENTINEL
$ErrorActionPreference = "Stop"
$RepoRoot = $PSScriptRoot
Set-Location $RepoRoot

Write-Host "== Checking Python =="
$PyCmd = Get-Command python -ErrorAction SilentlyContinue
if (-not $PyCmd) {
  throw "Python 3.11+ not found on PATH. Install Python from https://www.python.org/downloads/."
}
$PyVer = & python -c "import sys; print(f'{sys.version_info.major}.{sys.version_info.minor}')"
Write-Host "Found Python $PyVer"
& python -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 11) else 1)"
if ($LASTEXITCODE -ne 0) {
  throw "Python 3.11+ is required (found $PyVer)."
}

Write-Host "== Checking Node.js / npm =="
if (-not (Get-Command npm -ErrorAction SilentlyContinue)) {
  throw "Node.js / npm not found on PATH. Install Node.js LTS from https://nodejs.org/."
}

if (-not (Test-Path (Join-Path $RepoRoot ".venv\Scripts\python.exe"))) {
  Write-Host "== Creating virtual environment (.venv) =="
  & python -m venv .venv
}
$VenvPy = Join-Path $RepoRoot ".venv\Scripts\python.exe"

Write-Host "== Installing backend dependencies (.[ast,server,dev]) =="
& $VenvPy -m pip install --upgrade pip
& $VenvPy -m pip install -e ".[ast,server,dev]"
if ($LASTEXITCODE -ne 0) { throw "Backend pip install failed." }

Write-Host "== Installing and building web UI =="
Push-Location (Join-Path $RepoRoot "web")
try {
  npm install --no-audit --no-fund
  if ($LASTEXITCODE -ne 0) { throw "npm install failed." }
  npm run build
  if ($LASTEXITCODE -ne 0) { throw "npm run build failed." }
} finally {
  Pop-Location
}

if (-not (Test-Path (Join-Path $RepoRoot ".env"))) {
  Copy-Item (Join-Path $RepoRoot ".env.example") (Join-Path $RepoRoot ".env")
  Write-Host "Created .env from .env.example"
}

Write-Host "== Running environment doctor =="
& $VenvPy -m pr_sentinel.cli.main doctor
Write-Host "`nSetup complete. Start PR-SENTINEL with: .\start.ps1"
