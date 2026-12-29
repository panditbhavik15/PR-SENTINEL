# Developer helper script for Windows PowerShell (portable relative to repo root)
param(
  [Parameter(Mandatory=$false)]
  [ValidateSet("test","lint","typecheck","bench","build-ui","all")]
  [string]$Task = "all"
)

$ErrorActionPreference = "Stop"
$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
Set-Location $RepoRoot

$Py = Join-Path $RepoRoot ".venv\Scripts\python.exe"
if (-not (Test-Path $Py)) { $Py = "python" }
$Ruff = Join-Path $RepoRoot ".venv\Scripts\ruff.exe"
if (-not (Test-Path $Ruff)) { $Ruff = "ruff" }
$Mypy = Join-Path $RepoRoot ".venv\Scripts\mypy.exe"
if (-not (Test-Path $Mypy)) { $Mypy = "mypy" }

if ($Task -in @("lint","all")) { & $Ruff check src tests benchmarks }
if ($Task -in @("typecheck","all")) { & $Mypy }
if ($Task -in @("test","all")) { & $Py -m pytest }
if ($Task -in @("bench","all")) { & $Py -m pr_sentinel.cli.main bench --tiers 500,2500,8000,20000 --out benchmarks/runs }
if ($Task -in @("build-ui","all")) {
  Push-Location (Join-Path $RepoRoot "web")
  try { npm run build } finally { Pop-Location }
}
