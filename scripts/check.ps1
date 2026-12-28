# One-command local verification for PR-SENTINEL (Windows PowerShell).
$ErrorActionPreference = "Stop"
Set-Location (Join-Path $PSScriptRoot "..")

$python = ".venv/Scripts/python.exe"
if (-not (Test-Path $python)) { $python = "python" }
$ruff = ".venv/Scripts/ruff.exe"
if (-not (Test-Path $ruff)) { $ruff = "ruff" }

Write-Host "== Lint =="
& $ruff check src tests benchmarks
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

Write-Host "== Type check =="
& $python -m mypy
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

Write-Host "== Tests + coverage =="
& $python -m coverage run -m pytest -q
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
& $python -m coverage report
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

Write-Host "== Web build =="
if (-not (Test-Path "web/node_modules")) {
  Write-Error "web/node_modules missing; run 'npm ci' in web/ first."
  exit 1
}
Push-Location web
try {
  npm run build
  if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
} finally {
  Pop-Location
}
