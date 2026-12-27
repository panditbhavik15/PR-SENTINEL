# Developer helper script for Windows PowerShell (uses local .venv on E:)
param(
  [Parameter(Mandatory=$false)]
  [ValidateSet("test","lint","typecheck","bench","build-ui","all")]
  [string]$Task = "all"
)

$ErrorActionPreference = "Stop"
$Py = "E:\PR-SENTINEL\.venv\Scripts\python.exe"
$Ruff = "E:\PR-SENTINEL\.venv\Scripts\ruff.exe"
$Mypy = "E:\PR-SENTINEL\.venv\Scripts\mypy.exe"

if ($Task -in @("lint","all")) { & $Ruff check src tests benchmarks }
if ($Task -in @("typecheck","all")) { & $Mypy }
if ($Task -in @("test","all")) { & $Py -m pytest }
if ($Task -in @("bench","all")) { & $Py -m pr_sentinel.cli.main bench --tiers 500,2500,8000,20000 --out benchmarks/runs }
if ($Task -in @("build-ui","all")) {
  Push-Location "web"
  try { npm run build } finally { Pop-Location }
}
