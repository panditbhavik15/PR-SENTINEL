# PR Sentinel

[![CI](https://github.com/panditbhavik15/PR-SENTINEL/actions/workflows/ci.yml/badge.svg)](https://github.com/panditbhavik15/PR-SENTINEL/actions/workflows/ci.yml)

> **Open-source, self-hostable, local-first AI code review platform** — built with **SCALE + HERO v1.0**.
>
> **Current status:** **`Stage C — CREATION COMPLETE`**, hardened by a security/reliability audit, extended with the **Phase 2 Autonomous Review Intelligence Engine**, and upgraded with the **Phase 3 High-Performance AI Review, Language Freedom & CI/CD** platform (`57/57` tests, `83%` coverage, ruff and mypy clean). Core review engine, large-PR pipeline, Tree-sitter intelligence, pluggable AI providers with intelligent routing, hybrid security layer, Git adapters, CLI, FastAPI server, Phase 2 agents/fixes/memory/regressions/jobs, Phase 3 caching/routing/CI status policy, GitHub Actions workflows, and 12-screen React UI are implemented and tested locally. **Real-LLM accuracy benchmarks, live GitHub/GitLab/Bitbucket tests, external scanner binary runs, Docker image builds, and GitHub Actions workflow runs are `NOT RUN` on this host** — see `CREATION-STAGE-GATE.md` and `CI-CD-ARCHITECTURE.md`.

## Core Differentiators
1. **Intelligent large PR review (zero silent skips):** Explicit per-file status ledger (`REVIEWED`, `EXCLUDED` with reason, `FAILED` with reason, `PENDING`), Tree-sitter AST parsing (`Python`, `JS`, `TS`, `TSX` + fallback), import/test-pair/shared-symbol graph, context-aware batching, cross-file analysis, explicit limits, and SQLite WAL resumable checkpoints.
2. **Evidence-backed bug detection:** Actionable findings validated deterministically against real file paths, line ranges, and code snippets — with cross-batch deduplication, severity ranking, and honest *uncalibrated* categorical confidence labels.
3. **Hybrid security review with provenance:** License-clean deterministic scanner adapters (`Gitleaks`, `OSV-Scanner`, `Opengrep` with **user-supplied rules only** — no `semgrep-rules` bundled — plus a minimal `builtin-static` diff scanner) paired with AI contextual triage under strict provenance labels:
   - `CONFIRMED_SCANNER_FINDING`
   - `AI_SUGGESTED_FINDING`
   - `REQUIRES_MANUAL_VERIFICATION`
   Exports JSON, Markdown, GitLab Code Climate, and **OASIS SARIF 2.1.0**.
4. **High-performance model routing and caching (Phase 3):** role-based routing (fast, standard, deep, security) across Ollama, OpenAI-compatible, Anthropic, Gemini, and mock providers; automatic fallback; bounded retries with exponential backoff and jitter; rate-limit/timeout handling; SQLite review-result cache and bounded Tree-sitter parse cache with explicit invalidation; bounded background job workers; and separate CI review status policy.
5. **Autonomous review intelligence (Phase 2):** five specialized review agents (`security`, `bug_detection`, `architecture`, `performance`, `test_quality`) with a consensus engine that deduplicates findings and resolves conflicting severities; evidence-backed findings with `CONFIRMED` / `LIKELY` / `NEEDS_VALIDATION` / `FALSE_POSITIVE` statuses; bounded root-cause investigations; dry-run AI fix proposals validated in isolated copies and applied only after human approval; repository-scoped, expiring review memory; deterministic regression analysis; bounded parallel orchestration with retries, timeouts, progress, and cancellation; and dashboard panels for agents, evidence, patches, regressions, memory, timeline, tokens, and model cost.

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

### 3. Build the 12-Screen Web UI (optional — served directly by FastAPI)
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

CLI subcommands: `review`, `status`, `explain-exclusions`, `export`, `db purge`, `doctor`, `bench`, `serve`, `fix apply` (requires `--approve`), `memory list|delete|convention`, `autofix` (`generate`, `validate`, `preview`, `apply --yes`, `reject`, `list`, `metrics`), and `autonomous` (`index`, `search`, `run`, `metrics`, `events`, `recommendations`, `workflows`).

## Phase 5 — Autonomous Repository Intelligence
- **Monitoring & idempotent webhooks (`src/pr_sentinel/autonomous/monitor.py`):** Handles GitHub `pull_request` (`opened`, `synchronize`, `force_push`, `closed`, `merged`, `reopened`), `push` (dependency manifest changes), and `workflow_run` failures with HMAC verification, delivery-ID deduplication, opt-in `ScheduledMonitorLoop`, and idempotent PR comment markers (`auto_publish_comments=false` dry-run default).
- **Repository intelligence engine (`indexer.py`):** Incremental SHA-256 indexing into SQLite v6 (`repo_index_files`, `repo_index_symbols`, `repo_index_edges`); extracts Python AST symbols/complexity/FastAPI routes/Pydantic+SQL models, JS/TS functions/Express routes/imports, conventions, manifests, and git log history; dependency graph/cycle/coupling and transitive change-impact analysis; hybrid TF-IDF cosine code search.
- **Specialized multi-agent system (`agents.py`):** `CoordinatorAgent` with `heapq` priority queue, bounded `ThreadPoolExecutor`, shared `RepoContextBundle`, `ModelRouter` (fast vs reasoning routing + cost/token tracking), retries with backoff+jitter, timeouts, and cancellation coordinating `SecurityAgent`, `ReviewAgent`, `ArchitectureAgent`, `TestingAgent`, and `FixAgent` (never auto-applies).
- **Regression, recommendations & prioritization (`regression.py`, `recommendations.py`, `prioritization.py`):** Separates `newly_introduced` risks from `persisting_debt` and `resolved` items; emits evidence-backed recommendations across missing tests, complexity, dependencies, error handling, performance, architecture, security, and recurring CI failures; ranks findings `P0`–`P3` with owner-customizable rules.
- **Observability, API & dashboard:** Adds `/api/v1/autonomous/*` endpoints and the **Autonomous Intel** screen (`web/src/AutonomousPanel.tsx`).

```powershell
$env:PYTHONPATH = "src"
py -m pr_sentinel.cli.main autonomous index --repo-path . --repo-id local/pr-sentinel
py -m pr_sentinel.cli.main autonomous search --repo-id local/pr-sentinel --query "webhook hmac"
py -m pr_sentinel.cli.main autonomous run --repo-path . --base main --head HEAD --model-provider mock --no-fixes
py -m pr_sentinel.cli.main autonomous metrics
```

## Phase 4 — Intelligent Auto-Fix Engine
- **Detection & multi-language fix generation (`src/pr_sentinel/autofix/`):** Extends existing `ReviewFinding` categories (`missing_tests`, `configuration`) and generates structured patches (root cause, rationale, risk estimate, affected files, unified & side-by-side diff, SHA-256 hashes) via configurable `ModelProvider` adapters (`mock` deterministic offline rules, `ollama`, opt-in `openai_compat`).
- **Isolated sandbox validation (`validator.py`):** Copies the workspace to separate temp directories (excluding `.git`, `node_modules`, `.venv`, `.env*`, `*.pem`, `*.key`), applies the patch only in the sandbox, runs syntax/lint (`py_compile` + `ruff`, `node --check`, `yaml.safe_load`, `json.loads`), type checks (`mypy`/`tsc` when installed), tests (`pytest` when present), and patch safety checks, comparing baseline vs patched and rejecting any new failure or security regression.
- **Developer approval workflow & never auto-pushes:** Supports **Generate Fix**, **Validate Fix**, **Preview Diff**, **Apply Fix** (requires explicit `approved=True` / `--yes`, `VALIDATED` status, and matching SHA-256 hash), **Reject Fix**, and **Regenerate Fix** (feeds previous validation errors back). Never commits, merges, or pushes automatically.
- **API routes (protected by `PR_SENTINEL_SERVER_API_TOKEN` when set):**
  - `GET /api/v1/fixes/metrics`, `GET /api/v1/fixes`, `GET /api/v1/fixes/{fix_id}`, `GET /api/v1/fixes/{fix_id}/preview`
  - `POST /api/v1/fixes/generate`, `POST /api/v1/fixes/{fix_id}/validate`, `POST /api/v1/fixes/{fix_id}/apply`, `POST /api/v1/fixes/{fix_id}/reject`, `POST /api/v1/fixes/{fix_id}/regenerate`
- **Dashboard tab:** **Auto-Fix Engine** screen in `web/src/AutoFixPanel.tsx`.

Phase 2 flags: `review --no-multi-agent`, `--no-fixes`, `--no-memory`. Example safe fix flow:
```powershell
pr-sentinel review --provider local --repo-path . --model-provider ollama --format json --out review.json
pr-sentinel fix apply <run_id> <proposal_id> --repo-path . --approve
```

### 5. Run Verification Checks (one command + manual commands)

```powershell
# One command: backend lint, type check, tests with coverage, and web build
bash scripts/check.sh          # Git Bash / Linux / macOS
powershell -File scripts/check.ps1   # Windows PowerShell

# Phase 3 benchmark (simulated latency + cache call reduction)
.venv/Scripts/python.exe benchmarks/phase3_bench.py
```

#### Manual commands
```powershell
.\.venv\Scripts\ruff.exe check src tests benchmarks
.\.venv\Scripts\python.exe -m coverage run -m pytest -q
.\.venv\Scripts\python.exe -m coverage report
# Type check (note: on Windows hosts where AppControl blocks mypy 2.5.0's mypyc DLL, run pure-Python mypy wheel or Linux CI)
.\.venv\Scripts\mypy.exe
```

## Model Routing (Phase 3)

Set `PR_SENTINEL_MODEL_PROVIDER=router` and configure role targets. Each route uses the existing provider endpoints and environment keys. Fallbacks run in order after retries are exhausted; retries apply only to timeout, unavailable, and rate-limit errors.

```dotenv
PR_SENTINEL_MODEL_PROVIDER=router
PR_SENTINEL_ROUTER_FAST=mock:mock-deterministic-v1
PR_SENTINEL_ROUTER_STANDARD=ollama:qwen2.5-coder:7b
PR_SENTINEL_ROUTER_DEEP=ollama:qwen2.5-coder:14b
PR_SENTINEL_ROUTER_SECURITY=ollama:qwen2.5-coder:14b
PR_SENTINEL_ROUTER_FALLBACKS=mock:mock-deterministic-v1
PR_SENTINEL_ROUTER_RETRY_ATTEMPTS=1
PR_SENTINEL_ROUTER_BACKOFF_BASE_S=0.5
PR_SENTINEL_ROUTER_BACKOFF_MAX_S=8.0
PR_SENTINEL_OFFLINE=true
```

Role mapping: `security` agent uses the security route; `bug_detection` and `architecture` agents plus fix generation use deep; `performance` and `test_quality` use fast; other prompts use standard. Anthropic (`PR_SENTINEL_ANTHROPIC_API_KEY`) and Gemini (`PR_SENTINEL_GEMINI_API_KEY`) adapters are included and mock-tested; live API calls were not made on this host. See `config.example.yml` for YAML configuration and `CI-CD-ARCHITECTURE.md` for workflow variables and secrets.

## Model Provider Configuration
Configure via `.env` (see `.env.example`). The CLI and server load `.env` from the current working directory automatically; real environment variables override `.env` values. Unsafe model endpoint schemes and link-local/metadata addresses are rejected at config load.
- `mock` — deterministic local test provider (no network, no LLM).
- `ollama` — local inference (default target `qwen2.5-coder:7b`; on CPU-only `16 GB` RAM hosts, keep models to 3B–7B quantized — `RS-015`/`RS-023`).
- `openai_compat` — opt-in OpenAI-compatible HTTP endpoint (BYOK or local vLLM/LM Studio; egress guard disabled only when explicitly opted in).

### Phase 2 Configuration
Environment variables: `PR_SENTINEL_MULTI_AGENT`, `PR_SENTINEL_REVIEW_AGENTS` (comma-separated agent names), `PR_SENTINEL_MAX_PARALLEL_AGENTS`, `PR_SENTINEL_AGENT_TIMEOUT_S`, `PR_SENTINEL_INVESTIGATION_MAX_DEPTH`, `PR_SENTINEL_INVESTIGATION_MAX_FINDINGS`, `PR_SENTINEL_INVESTIGATION_TOKEN_BUDGET`, `PR_SENTINEL_FIX_GENERATION`, `PR_SENTINEL_FIX_MAX_PROPOSALS`, `PR_SENTINEL_FIX_TEST_TIMEOUT_S`, `PR_SENTINEL_MEMORY_ENABLED`, `PR_SENTINEL_MEMORY_TTL_DAYS`, `PR_SENTINEL_INPUT_COST_PER_1K_USD`, `PR_SENTINEL_OUTPUT_COST_PER_1K_USD`.

New API routes: `/api/v1/jobs` (create, get state, cancel), `/api/v1/runs/{run_id}/intelligence`, `/api/v1/runs/{run_id}/fixes/{proposal_id}/apply` (approval required), and `/api/v1/memory` (scoped list/delete/conventions).

## Repository Map

- **Application:** `src/pr_sentinel/` (`core/`, `autofix/`, `autonomous/`, `agents/`, `ci/`, `performance/`, `intelligence/`, `security/`, `providers/git/`, `providers/llm/`, `storage/`, `exporters/`, `server/`, `cli/`)
- **Web UI (14 views):** `web/` (Landing, Setup, Git Connections, Review Overview, PR Review Detail, File Status Ledger, Findings, Auto-Fix Engine, Autonomous Intel, Security Results, Agent Intelligence, Fixes & Regressions, Model Config, Self-Hosting)
- **Schemas, CI & Ops:** `schemas/`, `.github/workflows/`, `scripts/dev.ps1`, `Dockerfile`, `docker-compose.yml` *(Docker files not yet built/tested locally)*
- **Tests & Benchmarks:** `tests/` (architecture boundaries, unit, contract, security, integration/E2E), `benchmarks/` (`fixtures.py`, `runner.py`)
- **Shared Records & Gates:** `PROJECT_STATE.md`, `TASK_BOARD.md`, `DECISIONS.md`, `RESEARCH_LOG.md`, `SETUP-STAGE-GATE.md`, `CREATION-STAGE-GATE.md`, `manifest.json`
- **Docs & Specs:** `PROJECT_BRIEF.md`, `PRD.md`, `REQUIREMENTS.md`, `ARCHITECTURE.md`, `SYSTEM-DESIGN.md`, `DATA-MODEL.md`, `API-SPECIFICATION.md`, `TECHNOLOGY-DECISIONS.md`, `DEPLOYMENT-ARCHITECTURE.md`, `THREAT-MODEL.md`, `SECURITY-REQUIREMENTS.md`, `QUALITY-STRATEGY.md`, `RISK-REGISTER.md`, `BENCHMARK-PLAN.md`, `BENCHMARK-DATASET.md`, `EVALUATION-METRICS.md`, `BASELINE-RESULTS.md`, `PERFORMANCE-REPORT.md`, `SELF-HOSTING-PLAN.md`, `CONTRIBUTING.md`, `CODE_OF_CONDUCT.md`, `SECURITY.md`
- **Framework & Skills:** `MASTER-PROMPT.md`, `SCALE-PLAYBOOK.md`, `RESEARCH-AND-STANDARDS.md`, `framework/SCALE-HERO-ARCHITECTURE.md`, `skills/` (8 core), `templates/` (6), `category-packs/ai-code-review/` (10 domain skills)

## Honest Limitations (Read Before Deploying)
- **Not production-certified:** Local MVP verified via automated tests and deterministic mock fixtures only.
- **Safe fixes need human approval:** Fix proposals are dry-run artifacts. The engine validates workspace paths, runs only discovered related Python tests in a bounded temporary copy with a scrubbed environment, and never edits the original workspace until an explicit approval is sent to `POST /api/v1/runs/{run_id}/fixes/{proposal_id}/apply` or `pr-sentinel fix apply --approve`. It never pushes or merges pull requests.
- **CI/CD workflows are not executed on GitHub yet:** `.github/workflows/ci.yml`, `cd.yml`, and `ai-review.yml` are present and validated as YAML by tests, but this host cannot run GitHub Actions. CD deploy jobs skip unless repository variables and webhook secrets are configured; GHCR publishing uses the built-in `GITHUB_TOKEN`.
- **Model adapters for Anthropic and Gemini are mock-tested:** routing, fallback, retry, backoff, rate-limit handling, token tracking, and cost calculation were tested locally. Real vendor API calls and latency were not benchmarked.
- **Performance numbers use simulated latency:** see `PHASE3-BENCHMARK-RESULTS.md`. The 2.84x concurrency result uses a fixed 0.12 s provider sleep, and the cache result uses the deterministic mock provider; neither claims real-LLM speed or accuracy.
- **Result cache is local SQLite:** cache keys include diff hash, provider/model/routing, prompt version, policy, intelligence, scanners, workspace, and review-affecting memory. Cache is skipped for `--resume`, scanners-only runs, partial runs, and when disabled by configuration.
- **No new language was added:** Python handles the engine, providers, routing, caching, tests, and CI tooling; TypeScript handles the dashboard. A Go/Rust service would add cross-language deployment cost without a measured bottleneck large enough to justify it.
- **Webhooks validate only:** GitHub/GitLab/Bitbucket webhook routes verify signatures, limit body size, validate JSON objects, and deduplicate deliveries. They do **not** enqueue or start reviews yet; trigger runs with `POST /api/v1/runs`, `POST /api/v1/jobs`, or the CLI.
- **Background jobs are in-process and bounded:** `POST /api/v1/jobs` uses a bounded worker semaphore (`PR_SENTINEL_MAX_CONCURRENT_JOBS`, default 2), progress, and cooperative cancellation between batches/agents. Job state lives in memory and is lost on server restart; `POST /api/v1/runs` remains synchronous for compatibility.
- **Repository memory is local and bounded:** Memory stores redacted titles, fingerprints, summaries, feedback, and approved-fix evidence per repository with TTL expiration and deletion controls. It does not store full PR content or credentials. Feedback memory needs a stored run.
- **Server auth default:** Without `PR_SENTINEL_SERVER_API_TOKEN`, protected API routes accept only loopback clients. Set a token before binding a non-loopback host. Webhooks always fail closed without their configured secrets.
- **Review once per run:** Each invocation stores its own `run_id`; equivalent inputs share a non-unique `idempotency_key` index. Re-running the same diff is supported.
- **No proven real-LLM accuracy or max PR size yet:** Synthetic mock pipeline ran up to `50,000` lines in `4.2752s`, which measures CPU pipeline overhead **only** — real-LLM quality and latency benchmarks are `NOT RUN` (`BASELINE-RESULTS.md`, `PERFORMANCE-REPORT.md`).
- **Optional tools absent on reference dev host:** `tree_sitter` (2 existing unit tests fail without it), `mypy`, `coverage`, `shellcheck`, `ollama`, `gitleaks`, `osv-scanner`, `opengrep`, and `docker` were not installed during Phase 4 local verification.
- **Auto-Fix mock vs real LLM:** Offline tests exercise deterministic rewrite rules in `MockModelProvider` (`yaml.load`, `shell=True`, `verify=False`, `== None`, bare `except:`, `eval`, JS `var`/`==`); general-purpose semantic fixes require a real configured model (`ollama` or `openai_compat`). No live GitHub/GitLab/Bitbucket tests or remote GitHub Actions runs were executed on this branch.
- **Phase 5 indexing & multi-agent notes:** Semantic search currently uses a local SQLite TF-IDF cosine index (zero external daemon/cost); dense vector embeddings / `pgvector` are future plug-in options. Offline tests use deterministic `MockModelProvider` routing (fast vs reasoning names) rather than live commercial/Ollama LLM calls. GitHub live webhook delivery and remote Actions statuses were not run on this host.
- **Security detection is never complete:** Neither deterministic rules nor AI review can guarantee zero missed vulnerabilities. Do not post secrets or real credentials to public issues — see `SECURITY.md`.
