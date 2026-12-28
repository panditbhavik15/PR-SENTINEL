# PR Sentinel

> **Open-source, self-hostable, local-first AI code review platform** — built with **SCALE + HERO v1.0**.
>
> **Current status:** **`Stage C — CREATION COMPLETE (CONDITIONAL PASS)`**, plus a security and reliability audit (`38/38` tests, `81%` coverage, ruff and mypy clean). Core review engine, large-PR pipeline, Tree-sitter intelligence, pluggable AI providers, hybrid security layer, Git adapters, CLI, FastAPI server, and 10-screen React UI are implemented and tested locally (`38/38` tests, `81%` coverage). **Real-LLM accuracy benchmarks, live GitHub/GitLab/Bitbucket tests, external scanner binary runs, and Docker image builds are `NOT RUN` on this host** — see `CREATION-STAGE-GATE.md`.

## Core Differentiators
1. **Intelligent large PR review (zero silent skips):** Explicit per-file status ledger (`REVIEWED`, `EXCLUDED` with reason, `FAILED` with reason, `PENDING`), Tree-sitter AST parsing (`Python`, `JS`, `TS`, `TSX` + fallback), import/test-pair/shared-symbol graph, context-aware batching, cross-file analysis, explicit limits, and SQLite WAL resumable checkpoints.
2. **Evidence-backed bug detection:** Actionable findings validated deterministically against real file paths, line ranges, and code snippets — with cross-batch deduplication, severity ranking, and honest *uncalibrated* categorical confidence labels.
3. **Hybrid security review with provenance:** License-clean deterministic scanner adapters (`Gitleaks`, `OSV-Scanner`, `Opengrep` with **user-supplied rules only** — no `semgrep-rules` bundled — plus a minimal `builtin-static` diff scanner) paired with AI contextual triage under strict provenance labels:
   - `CONFIRMED_SCANNER_FINDING`
   - `AI_SUGGESTED_FINDING`
   - `REQUIRES_MANUAL_VERIFICATION`
   Exports JSON, Markdown, GitLab Code Climate, and **OASIS SARIF 2.1.0**.

## Git Platform Adapter Status (Honest Verification Matrix)

| Provider | Adapter Path | Status |
|---|---|---|
| **Local Git / Unified Diff** | `src/pr_sentinel/providers/git/local.py` | **`LIVE-INTEGRATION-TESTED`** |
| **GitHub** | `src/pr_sentinel/providers/git/github.py` | **`IMPLEMENTED` & `MOCK-TESTED`** (live test `NOT RUN`) |
| **GitLab** | `src/pr_sentinel/providers/git/gitlab.py` | **`IMPLEMENTED` & `MOCK-TESTED`** (live test `NOT RUN`) |
| **Bitbucket** | `src/pr_sentinel/providers/git/bitbucket.py` | **`IMPLEMENTED` & `MOCK-TESTED`** (live test `NOT RUN`) |

## Quickstart (Local, ₹0 Infrastructure)

### 1. Install Backend & CLI
Requires Python `3.11+` (tested locally on Python `3.14.3` Windows 11):

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[ast,server,dev]"
Copy-Item .env.example .env
```

### 2. Check Environment & Optional Tools
```powershell
.\.venv\Scripts\python.exe -m pr_sentinel.cli.main doctor
```
Reports Python version, Tree-sitter availability, local Ollama reachability, and installed scanner binaries (`gitleaks`, `osv-scanner`, `opengrep`).

### 3. Build the 10-Screen Web UI (optional — served directly by FastAPI)
Requires Node.js + npm (tested on Node `v24.14.1`):

```powershell
Push-Location web
npm install --no-audit --no-fund
npm run build
Pop-Location
```
Build outputs directly into `src/pr_sentinel/server/static/` (gitignored).

### 4. Run Reviews, Benchmarks, or Server
```powershell
# Review a local git diff / repo range (defaults to configured provider; use --model-provider mock for offline plumbing test)
.\.venv\Scripts\python.exe -m pr_sentinel.cli.main review --help

# Run synthetic tiered pipeline benchmark (500 to 50,000 changed lines, mock provider)
.\.venv\Scripts\python.exe -m pr_sentinel.cli.main bench --tiers 500,2500,8000,20000,50000 --model-provider mock --out benchmarks/runs

# Start FastAPI server + built React SPA locally
.\.venv\Scripts\python.exe -m pr_sentinel.cli.main serve --host 127.0.0.1 --port 8000
```

CLI subcommands: `review`, `status`, `explain-exclusions`, `export`, `db purge`, `doctor`, `bench`, `serve`.

### 5. Run Verification Checks
```powershell
.\.venv\Scripts\ruff.exe check src tests benchmarks
.\.venv\Scripts\python.exe -m coverage run -m pytest -q
.\.venv\Scripts\python.exe -m coverage report
# Type check (note: on Windows hosts where AppControl blocks mypy 2.5.0's mypyc DLL, run pure-Python mypy wheel or Linux CI)
.\.venv\Scripts\mypy.exe
```

## Model Provider Configuration
Configure via `.env` (see `.env.example`). The CLI and server load `.env` from the current working directory automatically; real environment variables override `.env` values. Unsafe model endpoint schemes and link-local/metadata addresses are rejected at config load.
- `mock` — deterministic local test provider (no network, no LLM).
- `ollama` — local inference (default target `qwen2.5-coder:7b`; on CPU-only `16 GB` RAM hosts, keep models to 3B–7B quantized — `RS-015`/`RS-023`).
- `openai_compat` — opt-in OpenAI-compatible HTTP endpoint (BYOK or local vLLM/LM Studio; egress guard disabled only when explicitly opted in).

## Repository Map

- **Application:** `src/pr_sentinel/` (`core/`, `intelligence/`, `security/`, `providers/git/`, `providers/llm/`, `storage/`, `exporters/`, `server/`, `cli/`)
- **Web UI (10 views):** `web/` (Landing, Setup, Git Connections, Review Overview, PR Review Detail, File Status Ledger, Findings, Security Results, Model Config, Self-Hosting)
- **Schemas & Ops:** `schemas/`, `scripts/dev.ps1`, `Dockerfile`, `docker-compose.yml` *(Docker files not yet built/tested locally)*
- **Tests & Benchmarks:** `tests/` (architecture boundaries, unit, contract, security, integration/E2E), `benchmarks/` (`fixtures.py`, `runner.py`)
- **Shared Records & Gates:** `PROJECT_STATE.md`, `TASK_BOARD.md`, `DECISIONS.md`, `RESEARCH_LOG.md`, `SETUP-STAGE-GATE.md`, `CREATION-STAGE-GATE.md`, `manifest.json`
- **Docs & Specs:** `PROJECT_BRIEF.md`, `PRD.md`, `REQUIREMENTS.md`, `ARCHITECTURE.md`, `SYSTEM-DESIGN.md`, `DATA-MODEL.md`, `API-SPECIFICATION.md`, `TECHNOLOGY-DECISIONS.md`, `DEPLOYMENT-ARCHITECTURE.md`, `THREAT-MODEL.md`, `SECURITY-REQUIREMENTS.md`, `QUALITY-STRATEGY.md`, `RISK-REGISTER.md`, `BENCHMARK-PLAN.md`, `BENCHMARK-DATASET.md`, `EVALUATION-METRICS.md`, `BASELINE-RESULTS.md`, `PERFORMANCE-REPORT.md`, `SELF-HOSTING-PLAN.md`, `CONTRIBUTING.md`, `CODE_OF_CONDUCT.md`, `SECURITY.md`
- **Framework & Skills:** `MASTER-PROMPT.md`, `SCALE-PLAYBOOK.md`, `RESEARCH-AND-STANDARDS.md`, `framework/SCALE-HERO-ARCHITECTURE.md`, `skills/` (8 core), `templates/` (6), `category-packs/ai-code-review/` (10 domain skills)

## Honest Limitations (Read Before Deploying)
- **Not production-certified:** Local MVP verified via automated tests and deterministic mock fixtures only.
- **No autofix yet:** Reviews report findings and suggested remediation text; the system does not edit files or apply patches.
- **Webhooks validate only:** GitHub/GitLab/Bitbucket webhook routes verify signatures, reject malformed/oversized payloads, and deduplicate deliveries. They do **not** enqueue or start reviews yet; trigger runs with `POST /api/v1/runs` or the CLI.
- **No queue or cancellation:** `POST /api/v1/runs` runs synchronously with provider/run timeouts; there is no background queue or cancel endpoint.
- **Server auth default:** Without `PR_SENTINEL_SERVER_API_TOKEN`, protected API routes accept only loopback clients. Set a token before binding a non-loopback host. Webhooks always fail closed without their configured secrets.
- **Review once per run:** Each invocation stores its own `run_id`; equivalent inputs share a non-unique `idempotency_key` index. Re-running the same diff is supported.
- **No proven real-LLM accuracy or max PR size yet:** Synthetic mock pipeline ran up to `50,000` lines in `4.2752s`, which measures CPU pipeline overhead **only** — real-LLM quality and latency benchmarks are `NOT RUN` (`BASELINE-RESULTS.md`, `PERFORMANCE-REPORT.md`).
- **Optional tools absent on reference dev host:** `ollama`, `gitleaks`, `osv-scanner`, `opengrep`, and `docker` were not installed during verification.
- **Security detection is never complete:** Neither deterministic rules nor AI review can guarantee zero missed vulnerabilities. Do not post secrets or real credentials to public issues — see `SECURITY.md`.
