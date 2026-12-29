# PR-SENTINEL Test Report

> **Date:** 2026-12-29  
> **Host:** Windows 11, Python 3.14.3, Vite 6.4.6  
> **Evidence boundary:** Local mocked/offline checks and live loopback HTTP server checks only. No live Gemini/Anthropic/Ollama API calls, live Git provider API calls, or external scanner binary runs were performed on this host.

## Summary of Executed Checks

| Check | Command | Result | Notes |
|---|---|---|---|
| **Lint** | `ruff check src tests benchmarks` | **PASS** (`All checks passed!`) | Zero lint or style errors |
| **Frontend Build** | `cd web && npm install --no-audit --no-fund && npm run build` | **PASS** (`1.57s`, 0 errors) | Built `src/pr_sentinel/server/static/` (`index.html`, CSS, JS) |
| **Live Health** | `GET http://127.0.0.1:8000/api/v1/health` | **PASS** (`200 {"status": "ok"}`) | Verified against running Uvicorn server |
| **Live Dashboard** | `GET http://127.0.0.1:8000/` | **PASS** (`200`, `<div id="root">`) | FastAPI serves built React SPA |
| **Live SPA Refresh** | `GET http://127.0.0.1:8000/runs/run-44d320153077` | **PASS** (`200`) | Client-side route fallback works |
| **Live Readiness** | `GET http://127.0.0.1:8000/api/v1/ready` | **PASS** (`200`, `status: "ready"`, `scanners: 3`) | Honest scanner detection |
| **Live Code Review (Mock)** | `POST http://127.0.0.1:8000/api/v1/runs` | **PASS** (`201`, `COMPLETED`, `findings=1`) | End-to-end SQLite + review pipeline |
| **Pytest (base host env)** | `pytest -q` (`PYTHONPATH=src`) | **50 passed, 7 failed** (`3.28s`) | See breakdown below |

## Breakdown of 7 Pytest Failures (Base Host Env)

No tests were deleted or weakened.

1. **5 failures — optional `tree-sitter` extra missing in base host Python** (resolved when running `.\setup.ps1`, which installs `.[ast,server,dev]`):
   - `tests/unit/test_audit_hardening.py::test_parser_multihunk_reconstruction_keeps_real_line_numbers`
   - `tests/unit/test_core_pipeline.py::test_tree_sitter_python_ts_syntax_error_and_fallback`
   - `tests/unit/test_core_pipeline.py::test_dependency_grouping_and_batching_with_overflow`
   - `tests/unit/test_phase2_intelligence.py::test_investigation_context_callers_tests_and_token_budget`
   - `tests/unit/test_phase2_intelligence.py::test_fix_generation_isolated_tests_path_validation_and_approval`
2. **2 failures — `OSError: [WinError 6] The handle is invalid` in `subprocess.run(["git", ...])`** inside the non-console redirected runner:
   - `tests/integration/test_e2e_and_large_pr.py::test_real_local_git_repo_cli_and_fastapi_e2e`
   - `tests/unit/test_phase2_intelligence.py::test_server_phase2_run_fix_apply_memory_and_jobs`

## Unverified Live Integrations

- **AI providers:** Live Gemini (`PR_SENTINEL_GEMINI_API_KEY`), Anthropic (`PR_SENTINEL_ANTHROPIC_API_KEY`), and local Ollama inference were **NOT RUN** on this host.
- **External scanners:** `gitleaks`, `osv-scanner`, and `opengrep` were not installed on this host (`builtin-static` scanner verified live).
- **Git platforms:** GitHub, GitLab, and Bitbucket adapters are `MOCK-TESTED` only.
- **License:** No `LICENSE` file exists (awaiting owner choice).
