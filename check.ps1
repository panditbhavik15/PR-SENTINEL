# Environment & readiness check for PR-SENTINEL (Windows PowerShell)
param(
  [string]$BindHost = "127.0.0.1",
  [int]$Port = 8000
)

$ErrorActionPreference = "Continue"
$RepoRoot = $PSScriptRoot
Set-Location $RepoRoot

$VenvPy = Join-Path $RepoRoot ".venv\Scripts\python.exe"
$Py = if (Test-Path $VenvPy) { $VenvPy } else { "python" }

Write-Host "== Python =="
& $Py -c "import sys; print(f'Python {sys.version.split()[0]} (ok={sys.version_info >= (3,11)})')"

Write-Host "== Required packages =="
& $Py -c "import importlib.util as u; pkgs=['fastapi','uvicorn','pydantic','httpx','jsonschema','yaml']; print({p: bool(u.find_spec(p)) for p in pkgs})"

Write-Host "== Frontend build =="
$IndexHtml = Join-Path $RepoRoot "src\pr_sentinel\server\static\index.html"
Write-Host ("static/index.html present: " + (Test-Path $IndexHtml))

Write-Host "== Environment file =="
Write-Host (".env present: " + (Test-Path (Join-Path $RepoRoot ".env")))
Write-Host (".env.example present: " + (Test-Path (Join-Path $RepoRoot ".env.example")))

Write-Host "== Port $Port / Health check =="
try {
  $Health = Invoke-RestMethod -Uri "http://${BindHost}:${Port}/api/v1/health" -TimeoutSec 2
  Write-Host ("Server running: status=" + $Health.status + " version=" + $Health.version)
} catch {
  Write-Host "Server not currently listening on http://${BindHost}:${Port} (start with: .\start.ps1)"
}
