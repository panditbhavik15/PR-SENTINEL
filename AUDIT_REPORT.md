# PR-SENTINEL Audit Report

> **Audit date:** 2026-12-29  
> **Host:** Windows 11, Python 3.14.3, Node/npm (Vite 6.4.6)  
> **Branch:** `fix/windows-local-readiness`

## Findings Summary

| ID | Severity | Issue Description | Root Cause | Affected Files | Solution Applied | Verification Method |
|---|---|---|---|---|---|---|
| AUD-01 | **Critical** | `scripts/dev.ps1` failed on any machine without `E:\PR-SENTINEL` | Hardcoded absolute `.venv` paths | `scripts/dev.ps1` | Resolved paths dynamically via `$PSScriptRoot` with fallback to `python`/`ruff`/`mypy` on `PATH` | Inspected & tested script syntax |
| AUD-02 | **High** | Frontend dev proxy and `.env.example` port mismatch | `web/vite.config.ts` proxied `/api` to `127.0.0.1:8088` and `.env.example` set `8088` while docs/start target `8000` | `web/vite.config.ts`, `.env.example` | Aligned both to `8000` | Live server check on `http://127.0.0.1:8000` |
| AUD-03 | **High** | Missing one-step Windows setup/start/stop/check workflow | Only `scripts/dev.ps1` and `scripts/check.ps1` existed | `setup.ps1`, `start.ps1`, `stop.ps1`, `check.ps1` | Added portable root PowerShell scripts with Python/Node checks, `.venv`, UI build, port/health polling, and PID-scoped shutdown | Verified live startup/health/shutdown & `check.ps1` |
| AUD-04 | **Medium** | Bare 404 on `GET /` when static UI is unbuilt | SPA route registered only inside `if STATIC_DIR.is_dir()` | `src/pr_sentinel/server/app.py` | Added explicit `GET /` handler returning `404 UI_NOT_BUILT` JSON guidance | `ruff check` + live `GET /` with built UI |
| AUD-05 | **Medium** | Stale documentation & conflicting test counts | `PROJECT_STATE.md` reflected `Stage C` (`24 passed`, `81%`) while `README.md` reported `Phase 3` (`57/57`, `83%`) | `PROJECT_STATE.md`, `README.md`, `GETTING_STARTED.md` | Recorded actual 2026-12-29 verified counts and added beginner guide | Reviewed against executed logs |
| AUD-06 | **Low** | No `LICENSE` file in repository | Awaiting explicit owner licensing decision (`DEC-014` / `DEC-016`) | `pyproject.toml` | Left unlicensed intentionally (no arbitrary license created) | Confirmed in `pyproject.toml` |
| AUD-07 | **Info** | Optional local runtimes absent on audit host | `tree-sitter`, `ollama`, `gitleaks`, `osv-scanner`, `opengrep`, `docker` not installed in base host env | Host environment | Documented honestly in `TEST_REPORT.md` & `GETTING_STARTED.md`; `.\setup.ps1` installs `.[ast,server,dev]` | `GET /api/v1/ready` & `pytest` output |

## Security & Secret Hygiene Check
- No API keys, tokens, or passwords hardcoded in source code or scripts.
- `.env` remains gitignored; only `.env.example` is tracked.
- `app.py` enforces bearer-token auth for non-loopback clients and constant-time HMAC signature checks for GitHub/GitLab/Bitbucket webhooks.
