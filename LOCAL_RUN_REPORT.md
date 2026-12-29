# PR-SENTINEL Local Run Report

> **Date:** 2026-12-29  
> **Host:** Windows 11, Python 3.14.3 (`C:\Users\Bhavik\AppData\Local\Python\bin\python.exe`)  
> **Server Status:** Running live at `http://127.0.0.1:8000` (PID `18916`, `PR_SENTINEL_MODEL_PROVIDER=mock`, `PR_SENTINEL_OFFLINE=true`)

## Errors Discovered & Fixed

1. **`python` on default Windows `PATH` hit Microsoft Store alias** when `.venv` had not been created yet (`Python was not found`).
   - **Fix:** Updated `start.ps1` and `check.ps1` with a `Resolve-Python` helper that checks `.venv\Scripts\python.exe`, then `%LOCALAPPDATA%\Python\bin\python.exe`, then non-`WindowsApps` `python` on `PATH`.
2. **Duplicate-process guard & auto-build check in `start.ps1`**
   - **Fix:** Checks if `http://127.0.0.1:8000/api/v1/health` is already responding before spawning a new process, and automatically runs `npm run build` in `web/` if `static/index.html` is missing.

## Files Modified / Created

- Modified: `start.ps1`, `check.ps1`
- Created: `LOCAL_RUN_REPORT.md`

## Actual Verification Results

| Check | Status | Details |
|---|---|---|
| `.\check.ps1` | **Verified (PASS)** | Python `3.14.3`, all 6 core packages present, `static/index.html` present, server healthy on port `8000` |
| `GET http://127.0.0.1:8000/` | **Verified (PASS)** | `200`, contains `<div id="root">` |
| `GET /assets/*` | **Verified (PASS)** | Bundled JS and CSS assets return `200` |
| `GET http://127.0.0.1:8000/api/v1/health` | **Verified (PASS)** | `200 {"status": "ok", "version": "0.1.0"}` |
| `GET http://127.0.0.1:8000/api/docs` | **Verified (PASS)** | `200` (FastAPI Swagger UI) |
| `GET http://127.0.0.1:8000/api/v1/runs` | **Verified (PASS)** | Responds cleanly with persisted SQLite runs |
| Automated browser visual check | **Not verified** | Chrome remote debugging was not enabled (`DevToolsActivePort` not found); user can open `http://127.0.0.1:8000` directly in their browser |
| Live Gemini / Anthropic / Ollama & external scanners | **Configuration-dependent** | Requires user API keys / local installs (`gitleaks`, `osv-scanner`, `opengrep`) |

## Start & Stop Commands

```powershell
# Start (auto-detects Python & builds UI if missing)
powershell -ExecutionPolicy Bypass -File .\start.ps1

# Stop
powershell -ExecutionPolicy Bypass -File .\stop.ps1

# Check environment & health
powershell -ExecutionPolicy Bypass -File .\check.ps1
```
