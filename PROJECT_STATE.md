# Project State — PR Sentinel

> Source of truth for current stage, verified facts, assumptions, risks, and next actions. Maintained by **HERO Orchestrator**.

- **Project name:** PR Sentinel
- **Project category:** AI-powered developer tooling / intelligent open-source code review platform
- **Complexity classification:** **HIGH** (untrusted code input, indirect prompt injection exposure, hybrid security scanning, multi-platform Git adapters, large-PR resumability, AI accuracy evaluation, self-hosted ops boundaries)
- **Current SCALE stage:** `C — CREATION (COMPLETE — CONDITIONAL PASS; Stage A NOT started)`
- **Execution mode:** `tools-assisted single agent` *(specialist roles simulated sequentially by HERO; no separate autonomous sub-agents invoked)*
- **Budget constraint:** `₹0` additional infrastructure expenditure
- **Repository:** `https://github.com/panditbhavik15/PR-SENTINEL.git` (local workspace: `E:\PR-SENTINEL`)
- **Framework baseline:** SCALE + HERO v1.0 (preserved from `E:\SCALE-HERO-v1`; original `ARCHITECTURE.md` backed up at `framework/SCALE-HERO-ARCHITECTURE.md`)
- **Overall status:** `STAGE C MVP BUILT & TESTED — CREATION GATE: CONDITIONAL PASS`
- **Last updated:** `2026-12-27`

## Outcome
Build an extensible, self-hostable, local-first open-source AI code review platform across GitHub, GitLab, and Bitbucket that handles large PRs with zero silent file skips, produces verified evidence-backed bug findings, and fuses deterministic OSS security scanners with AI review under strict provenance labels.

## Completed Work (Stage C — Creation, Milestones 1–9)
- **Foundation & CLI/API/DB:** `pyproject.toml`, `.env.example`, `.gitignore`, `Dockerfile` & `docker-compose.yml` (unbuilt locally — Docker absent), `scripts/dev.ps1`, JSON schemas (`schemas/finding.schema.json`, `schemas/report.schema.json`), SQLite WAL store + migrations + `db purge`, FastAPI server, and CLI (`review`, `status`, `explain-exclusions`, `export`, `db purge`, `doctor`, `bench`, `serve`).
- **Provider-independent review engine (`src/pr_sentinel/core/`):** Normalized domain models, diff parser/normalizer, classifier, File-Status Ledger (`REVIEWED` / `EXCLUDED` / `FAILED` / `PENDING`), logical grouping, context-aware batcher, evidence validator, dedup, ranker, redaction, and resumable orchestrator. Zero forbidden Git/LLM/web/sqlite imports (enforced by `tests/test_architecture_boundaries.py`).
- **Code intelligence (`src/pr_sentinel/intelligence/`):** Tree-sitter AST parsing (`Python`, `JS`, `TS`, `TSX` + fallback) and import/test-pair/shared-symbol graph with contract digests.
- **Model providers (`src/pr_sentinel/providers/llm/`):** Replaceable `ModelProvider` protocol, `mock`, `ollama`, and opt-in `openai_compat` HTTP adapters + prompt builder & structured output validation.
- **Security (`src/pr_sentinel/security/`):** Prompt-injection detector/guard, `builtin-static` diff scanner (live-verified), plus `gitleaks`, `osv-scanner`, and `opengrep` (user-supplied rules only; no `semgrep-rules` bundled) adapters. Canonical provenance labels (`DEC-017`): `CONFIRMED_SCANNER_FINDING`, `AI_SUGGESTED_FINDING`, `REQUIRES_MANUAL_VERIFICATION`. SARIF 2.1.0 + GitLab Code Climate + Markdown + JSON exporters.
- **Git adapters (`src/pr_sentinel/providers/git/`):**
  - `local`: **`LIVE-INTEGRATION-TESTED`**
  - `github`: **`IMPLEMENTED` & `MOCK-TESTED`**
  - `gitlab`: **`IMPLEMENTED` & `MOCK-TESTED`**
  - `bitbucket`: **`IMPLEMENTED` & `MOCK-TESTED`**
- **Frontend (`web/`):** Vite + React + TypeScript + Tailwind SPA covering all 10 screens, built cleanly in `1.55s` into `src/pr_sentinel/server/static/` and verified served by FastAPI (`GET /` → `200`, `text/html; charset=utf-8`, `<div id="root">`).

## Windows Local Readiness Audit (`2026-12-29`)
- **Fixed:**
  - `scripts/dev.ps1`: removed hardcoded `E:\PR-SENTINEL` paths; resolved relative to repo root with system fallback.
  - `web/vite.config.ts` & `.env.example`: aligned default dev proxy and server port to `8000` (previously `8088`).
  - `src/pr_sentinel/server/app.py`: added explicit `UI_NOT_BUILT` JSON response on `GET /` when static assets have not been built yet.
  - Added portable Windows scripts: `setup.ps1`, `start.ps1`, and `stop.ps1`.
- **Verified live on Windows 11 (Python `3.14.3`, Node `npm run build`):**
  - `web` build (`npm install --no-audit --no-fund && npm run build`): **passed (`1.57s`, 0 errors)**.
  - `ruff check src tests benchmarks`: **`All checks passed!`**.
  - Live server at `http://127.0.0.1:8000` (`PR_SENTINEL_MODEL_PROVIDER=mock`): `GET /` → `200` (`<div id="root">`), `GET /api/v1/health` → `200 {"status": "ok"}`, `GET /api/v1/ready` → `200 {"status": "ready", "scanners": 3}`, `POST /api/v1/runs` → `201 COMPLETED (findings=1)`, `GET /runs/<id>` SPA fallback → `200`.
  - `pytest` (base host env without optional `tree-sitter` extra): **`50 passed, 7 failed`** — 5 failures are due to optional `tree-sitter` not being installed in the base Python env (fixed by `.\setup.ps1` installing `.[ast,server,dev]`), and 2 are redirected-handle `WinError 6` errors in `subprocess.run(["git", ...])` inside this non-console runner.
- **Unverified external integrations:** live Gemini/Anthropic/Ollama API calls, live GitHub/GitLab/Bitbucket tokens, and external binaries (`gitleaks`, `osv-scanner`, `opengrep`, `docker`) were not installed/run on this host.

## Latest Verified Checks (`2026-12-27`)
- `ruff check src tests benchmarks` → **`All checks passed!`** (`0` errors)
- `mypy 2.4.1 --platform linux` (via isolated venv; `mypy 2.5.0` DLL blocked by Windows AppControl) → **`Success: no issues found in 48 source files`**
- `pytest` (with `coverage run`) → **`24 passed, 1 warning in 2.23s`** (`StarletteDeprecationWarning` on `httpx`/`TestClient`); coverage **`81%`** (`3231` stmts, `614` miss, threshold `70%`)
- `web` build (`npm run build`) → **passed (`1.55s`, 0 errors)**; FastAPI SPA check → **`ROOT_STATUS 200`**, **`HEALTH_STATUS 200`**
- `pr-sentinel bench --tiers 500,2500,8000,20000,50000 --model-provider mock --out benchmarks/runs` → **all 5 tiers `COMPLETED`**, `100.0%` file accounting, `0` failed batches (`0.0291s` at `500` lines to `4.2752s` at `50,000` lines; **synthetic plumbing only — real-LLM quality/latency benchmarks remain `NOT RUN`**)
- `pr-sentinel doctor` → `Python 3.14.3`, `Tree-sitter: True`, `ollama` unreachable (`WinError 10061`), `gitleaks`/`osv-scanner`/`opengrep` not installed.

## Open Conditions / Blockers (`CREATION-STAGE-GATE.md` → `CONDITIONAL PASS`)
1. **License approval pending (`DEC-014`, `DEC-016`):** No `LICENSE` file exists yet; owner must choose `Apache-2.0` (recommended), `MIT`, or `AGPL-3.0` before public release.
2. **Optional local runtimes missing (`RS-023`):** `ollama`, `gitleaks`, `osv-scanner`, `opengrep`, and `docker` are not installed on the local host; live local LLM inference, external scanner runs, and Docker builds remain `NOT RUN`.
3. **Live Git provider tests `NOT RUN`:** GitHub, GitLab, and Bitbucket adapters are `MOCK-TESTED`, awaiting authorized test credentials/sandboxes.
4. **Real-LLM OSS benchmarks `NOT RUN`:** Only deterministic synthetic mock pipeline benchmarks were executed (`BASELINE-RESULTS.md` Section 4). Do not claim real-LLM accuracy or throughput yet.
5. **Repo visibility decision pending (`ASM-011`):** Confirm `public` vs `private` before wiring GitHub Actions CI in Stage A.

## Key Decisions (`DECISIONS.md`)
- Preserved: `DEC-001`–`DEC-015` (Stage S framework & architecture decisions).
- Added in Stage C: `DEC-016` (Stage C authorized without creating `LICENSE`), `DEC-017` (canonical 3-value provenance labels), `DEC-018` (FastAPI + static Vite/React SPA + all 3 Git adapters included in Stage C MVP).

## Single Next Action
**Review `CREATION-STAGE-GATE.md` (`CONDITIONAL PASS`), choose the open-source license (`Apache-2.0`, `MIT`, or `AGPL-3.0`), and optionally install `ollama` + external scanners (`gitleaks`, `osv-scanner`, `opengrep`) on a target host to run real-LLM & scanner benchmarks before authorizing Stage A — AUTOMATION.**
