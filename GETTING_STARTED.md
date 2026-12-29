# Getting Started with PR-SENTINEL (Windows 10/11)

This guide explains how to install, configure, start, test, stop, and troubleshoot **PR-SENTINEL** on a Windows computer.

## Prerequisites

- **Python 3.11+** (verify with `python --version`)
- **Node.js LTS + npm** (verify with `node --version` and `npm --version`)
- **Git** (verify with `git --version`)
- Optional: **Ollama** (for local offline AI reviews), **gitleaks**, **osv-scanner**, **opengrep**

## 1. Open the Project

Open the folder `C:\Users\Bhavik\.gemini\antigravity\scratch\PR-SENTINEL` in **VS Code**, **Cursor**, or **Claude Code** (`File -> Open Folder...`).

Open a **PowerShell** terminal inside the editor (`Terminal -> New Terminal`).

## 2. One-Step Setup

Run the automated setup script (creates `.venv`, installs backend dependencies including `.[ast,server,dev]`, installs `web/` packages, builds the React UI, creates `.env` from `.env.example`, and runs `doctor`):

```powershell
powershell -ExecutionPolicy Bypass -File .\setup.ps1
```

Or run the steps manually:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[ast,server,dev]"
Copy-Item .env.example .env
Push-Location web
npm install --no-audit --no-fund
npm run build
Pop-Location
```

## 3. Configure `.env` Safely

Open `.env` in your editor. **Never commit `.env` or share API keys/tokens publicly.**

Key settings:
- **Offline test mode (no API key required):**
  ```dotenv
  PR_SENTINEL_MODEL_PROVIDER=mock
  PR_SENTINEL_OFFLINE=true
  ```
- **Local Ollama mode:**
  ```dotenv
  PR_SENTINEL_MODEL_PROVIDER=ollama
  PR_SENTINEL_MODEL_NAME=qwen2.5-coder:7b
  PR_SENTINEL_OLLAMA_BASE_URL=http://127.0.0.1:11434
  ```
- **Cloud providers (Gemini / Anthropic):**
  Set `PR_SENTINEL_OFFLINE=false` and fill in `PR_SENTINEL_GEMINI_API_KEY` or `PR_SENTINEL_ANTHROPIC_API_KEY`.
- **Server port:** defaults to `PR_SENTINEL_SERVER_PORT=8000`.

## 4. Start PR-SENTINEL

```powershell
powershell -ExecutionPolicy Bypass -File .\start.ps1
```

This launches the FastAPI server + built React dashboard and waits until the health check responds.

- **Local dashboard:** http://127.0.0.1:8000
- **API health check:** http://127.0.0.1:8000/api/v1/health
- **API readiness & scanners:** http://127.0.0.1:8000/api/v1/ready
- **Interactive API docs:** http://127.0.0.1:8000/api/docs

## 5. Stop or Restart the Server

```powershell
# Stop
powershell -ExecutionPolicy Bypass -File .\stop.ps1

# Restart after changing code or .env
powershell -ExecutionPolicy Bypass -File .\stop.ps1
powershell -ExecutionPolicy Bypass -File .\start.ps1
```

If you changed frontend files in `web/`, rebuild the UI before restarting:

```powershell
Push-Location web
npm run build
Pop-Location
```

## 6. Check Whether the Server Is Running

```powershell
Invoke-RestMethod -Uri "http://127.0.0.1:8000/api/v1/health"
```

Expected response: `status: ok`.

## 7. Run Tests and Checks

```powershell
powershell -File scripts\check.ps1
# Or individually:
.\.venv\Scripts\ruff.exe check src tests benchmarks
.\.venv\Scripts\python.exe -m pytest -q
```

## 8. Troubleshooting

| Problem | Fix |
|---|---|
| `python` not found | Install Python 3.11+ and check **"Add Python to PATH"**. |
| `ExecutionPolicy` error running `.ps1` | Use `powershell -ExecutionPolicy Bypass -File .\setup.ps1`. |
| Port `8000` already in use | Run `.\stop.ps1`, or start on another port: `.\start.ps1 -Port 8001`. |
| `UI_NOT_BUILT` on `http://127.0.0.1:8000` | Run `npm run build` inside `web/` (or re-run `.\setup.ps1`). |
| `tree_sitter` tests fail | Install optional AST extra: `.\.venv\Scripts\python.exe -m pip install -e ".[ast]"`. |
| Ollama unreachable | Start Ollama locally or set `PR_SENTINEL_MODEL_PROVIDER=mock` in `.env` for offline testing. |
| Scanners show unavailable | Optional tools (`gitleaks`, `osv-scanner`, `opengrep`) are detected automatically when installed on `PATH`; `builtin-static` always works without them. |

## Verification Checklist

- [x] Project dependencies installed (backend deps + `web/node_modules`).
- [x] Frontend successfully built (`web` built in `1.57s` into `src/pr_sentinel/server/static/`).
- [x] Backend successfully started on `http://127.0.0.1:8000`.
- [x] Local dashboard accessible (`GET /` → `200`, `<div id="root">`).
- [x] API health check successful (`GET /api/v1/health` → `200 {"status": "ok"}`).
- [x] AI review workflow tested (`POST /api/v1/runs` with `mock` provider → `201 COMPLETED`, `findings=1`).
- [x] Remaining issues documented (optional `tree-sitter` extra not installed in base host Python; live Gemini/Anthropic/Ollama and external scanner binaries not run on this host).
