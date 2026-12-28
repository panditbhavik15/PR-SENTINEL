# Architecture — PR Sentinel & HERO Team Architecture

> **Owner:** `software-engineering` & `hero-orchestrator` (simulated sequentially by HERO)
> **Stage:** `S — SETUP` | **Task:** `PR-011`, `PR-013`, `PR-014` | **Last updated:** `2026-12-27`
>
> **Framework preservation notice:** The original SCALE + HERO v1.0 Team Architecture is preserved verbatim in **Part 2** below and as an untouched snapshot at `framework/SCALE-HERO-ARCHITECTURE.md`.

---

## Part 1 — PR Sentinel Technical Architecture

### 1. Core Architectural Principles (`Future you` + `/lindy`)
1. **Strict hexagonal / ports-and-adapters core:** The review engine (`core/`) MUST have **zero imports** of GitHub/GitLab/Bitbucket SDKs, FastAPI, Celery, Redis, or any specific LLM vendor SDK.
2. **Untrusted-input isolation:** All repository content (source files, diffs, comments, PR metadata, scanner inputs) is untrusted data. Never execute repo code (tests, builds, hooks, linters loading arbitrary repo plugins) inside the main application process.
3. **Zero silent loss:** Every changed file enters a durable **File-Status Ledger** and ends in `REVIEWED`, `EXCLUDED (reason)`, `FAILED (reason)`, or `PENDING`.
4. **Deterministic before probabilistic:** Use Tree-sitter CST, import/symbol graphs, regex/rule classifiers, and deterministic security scanners (Gitleaks, OSV-Scanner, Opengrep/Semgrep CE engine) *before* and *alongside* LLM reasoning, and deterministically validate every AI finding's evidence before publishing.
5. **Local-first, zero-cost core:** Run completely offline via CLI + SQLite + Ollama. Add FastAPI, PostgreSQL, Redis/worker queue, and Next.js dashboard only in P1 self-hosted server mode.
6. **Replaceable model & Git providers:** Adding GitLab, Bitbucket, vLLM, Anthropic, or a custom local model requires implementing one small protocol adapter + contract tests.

### 2. High-Level System Context

```mermaid
flowchart TD
  subgraph Sources["Untrusted Git Platforms & Local Repos"]
    GH["GitHub (P0)<br/>REST / Webhooks / Git Clone"]
    GL["GitLab (P1)<br/>REST / Webhooks / Git Clone"]
    BB["Bitbucket (P1)<br/>REST / Webhooks / Git Clone"]
    LOC["Local Git Repo (P0)<br/>base..head / patch"]
  end

  subgraph Adapters["Adapters Layer (Zero Core Coupling)"]
    GHA["GitHubAdapter"]
    GLA["GitLabAdapter (P1)"]
    BBA["BitbucketAdapter (P1)"]
    LOCA["LocalGitAdapter"]
  end

  subgraph Core["PR Sentinel Core Review Engine (Provider-Agnostic Python)"]
    NORM["Diff Normalizer + File Classifier"]
    LEDGER["File-Status Ledger +<br/>SQLite / Postgres Checkpoint Store"]
    INTEL["Tree-sitter CST + Symbol/Import Graph"]
    BATCH["Logical Grouper +<br/>Token-Budgeted Batcher"]
    SEC["Deterministic Security Runner<br/>(Sandboxed Subprocess / Container)"]
    REV["Individual + Cross-File Reviewer"]
    POST["Deduplicator + Evidence Validator +<br/>Severity Ranker + Redactor"]
    EXP["Unified Exporters<br/>(Markdown, JSON, SARIF 2.1.0)"]
  end

  subgraph Models["Replaceable Model Providers"]
    OL["Ollama (P0 Local Default)"]
    OAI["OpenAI-Compatible HTTP (P0 Opt-in)"]
    MOCK["Deterministic Mock (P0 Tests)"]
  end

  subgraph Surfaces["User & CI Surfaces"]
    CLI["CLI / GitHub Action (P0)"]
    API["FastAPI Webhook Server + Worker (P1)"]
    UI["Next.js / React Review Dashboard (P1)"]
  end

  GH --> GHA
  GL --> GLA
  BB --> BBA
  LOC --> LOCA
  GHA --> NORM
  GLA --> NORM
  BBA --> NORM
  LOCA --> NORM

  NORM --> LEDGER
  NORM --> INTEL
  NORM --> SEC
  INTEL --> BATCH
  BATCH --> REV
  SEC --> POST
  REV <--> Models
  REV --> POST
  POST --> LEDGER
  POST --> EXP

  EXP --> CLI
  EXP --> GHA
  EXP --> GLA
  EXP --> BBA
  EXP --> API
  API --> UI
```

### 3. Layer Boundaries & Planned Repository Structure (Target for Stage C — NOT Created Yet)

```text
pr-sentinel/
├── src/pr_sentinel/
│   ├── core/                  # Pure domain: models, ledger, classifier, batcher, dedup, validator, ranker
│   ├── intelligence/          # Tree-sitter parser wrappers, symbol extraction, import/dependency graph
│   ├── security/              # Subprocess/sandbox runners: gitleaks, osv-scanner, opengrep/semgrep-ce, redaction
│   ├── providers/
│   │   ├── git/               # GitProviderAdapter protocol + local, github (P0), gitlab/bitbucket (P1)
│   │   └── llm/               # ModelProvider protocol + mock, ollama, openai_compat (P0)
│   ├── storage/               # CheckpointStore protocol + sqlite (P0), postgres (P1)
│   ├── exporters/             # markdown, json, sarif_v210, (gitlab_codeclimate P1)
│   ├── pipeline/              # 18-step orchestrator, retry/circuit-breaker, partial-result builder
│   └── cli/                   # Typer/argparse entrypoint + benchmark command
├── schemas/                   # Canonical JSON Schemas (finding, ledger, report, sarif ref)
├── tests/                     # Unit, contract, prompt-injection, large-diff, offline-egress tests
├── benchmarks/                # Dataset manifest, harness, fixture specs (no unverified claims)
├── server/                    # (P1 only) FastAPI webhook receiver + worker entrypoint
└── web/                       # (P1 only) Next.js + React + Tailwind + shadcn/ui dashboard
```

### 4. Trust Boundaries

| Boundary | Untrusted Side | Trusted Side | Control |
|---|---|---|---|
| **TB-1: Git / Webhook ingress** | Incoming webhook payload, PR title/body, repo URL | PR Sentinel control plane | HMAC/token verification, replay check, repo/host allowlist, SSRF guard |
| **TB-2: Repo content → Engine** | Source files, comments, commit messages, symlinks, diffs | Parser, graph builder, LLM prompts | Path-traversal check, no symlink escape, size/depth limits, no code execution |
| **TB-3: Engine → Deterministic scanners** | Untrusted files scanned by CLI binaries | Scanner subprocess | Argv list (no `shell=True`), resource limits (`rlimit`/timeout/mem), read-only mount, isolated container in server mode |
| **TB-4: Engine → LLM prompt** | Diff hunks + comments containing indirect prompt injection | System policy & output parser | Strict delimiters, read-only tool policy (no tool side effects), JSON schema parsing, evidence validator |
| **TB-5: Engine → Outbound publisher** | Generated PR comments & SARIF | Git platform / developer browser | Secret redaction, markdown image/link stripping (prevent exfil pixels), idempotent comment markers, dry-run default |
| **TB-6: Engine → Auto-Fix sandbox & workspace** | Untrusted repo files, LLM-proposed patches | Developer workspace & host secrets | Path/symlink/allowlist/protected-path validation, temp-dir copy excluding `.env*`/`*.pem`/`*.key`, secret-stripped env (`build_sandbox_env`), baseline-vs-patched rejection of new failures/regressions, explicit `approved=True` + SHA-256 drift check (never auto-commits/pushes), SQLite audit trail |

### 5. Phase 4 Auto-Fix Engine Module (`src/pr_sentinel/autofix/`)

The Auto-Fix Engine sits outside `core/` so hexagonal boundaries remain clean (`core/` keeps zero FastAPI/LLM/SQLite imports):

- `models.py` — `FixStatus`, `RiskLevel`, `ValidationStepResult`, `SideBySideFileDiff`, `FixQualityScore` (uncalibrated heuristic), `BaselineComparison`, `FixProposal`, `FixAuditEntry`, `AutoFixMetrics`.
- `security.py` — `validate_fix_path`, `build_sandbox_env`, `check_patch_safety`, `sanitize_untrusted_code_for_fix`.
- `patcher.py` — language detection, SHA-256 hashing, deterministic unified/side-by-side diffs, non-empty/NUL validation, atomic file replacement.
- `generator.py` — schema-validated patch generation with sliding-window RPM rate limiting, exponential-backoff retries, cache-key lookup, and token/cost accounting.
- `validator.py` — isolated dual-sandbox (`base` vs `patch`) runner executing `apply_patch`, `lint_syntax`, `type_check`, `tests`, and `security`, rejecting fixes that introduce new failures.
- `quality.py` — heuristic quality & risk scorer with explicit uncalibrated disclaimer.
- `engine.py` — `AutoFixEngine` orchestrating bounded concurrent generation (`ThreadPoolExecutor`), validation, preview, explicit approval-gated apply, rejection, regeneration, metrics, and audit logging.

**Storage migration v2 (`src/pr_sentinel/storage/migrations.py`):** Adds `fix_proposals`, `fix_audit_log`, and `fix_cache` tables guarded by `threading.RLock()` in `SQLiteCheckpointStore`.

### 6. Phase 5 Autonomous Repository Intelligence (`src/pr_sentinel/autonomous/`)

Sits cleanly outside `core/` and reuses `ReviewEngine`, `AutoFixEngine`, `GitHubAdapter` HMAC checks, `prompt_guard`, and `SQLiteCheckpointStore` (all SQLite operations locked with `threading.RLock()` for safe multi-agent concurrency):

- `models.py` — events, indexed files/symbols/endpoints/models, change-impact, prioritized findings (`P0`–`P3`), recommendations, regression report, task/log/metrics records.
- `indexer.py` — incremental SHA-256 repository indexer, Python AST + JS/TS/SQL/manifest extractors, dependency graph/cycle/coupling analyzer, transitive change-impact analysis, and SQLite TF-IDF hybrid search (chosen for zero daemon cost and reproducible offline execution).
- `prioritization.py` — explainable configurable weighted scoring (`severity`, `exploitability`, `business_multiplier`, `change_size`, `regression_probability`, `confidence_evidence`, owner rules).
- `regression.py` — content fingerprinting comparing against `issue_history` (`newly_introduced` vs `persisting_debt` vs `resolved`), Auto-Fix regression cross-check, and optional sandboxed test re-run.
- `recommendations.py` — evidence-backed recommendations across missing tests, complexity refactors, changed/vulnerable deps, error handling, performance, architecture, security, and recurring CI failures.
- `agents.py` — `CoordinatorAgent` with `heapq` priority queue, bounded `ThreadPoolExecutor`, shared immutable `RepoContextBundle`, `ModelRouter` (fast vs reasoning routing + cost/token accounting), retries with backoff+jitter, cancellation, and 5 specialized agents (`SecurityAgent`, `ReviewAgent`, `ArchitectureAgent`, `TestingAgent`, `FixAgent`).
- `monitor.py` — HMAC-verified idempotent GitHub webhook handler, force-push/merged/closed/reopened/dependency/workflow classification, opt-in `ScheduledMonitorLoop`, and idempotent PR comment marker publisher (dry-run by default).

**Storage migration v3:** Adds `repo_index_files`, `repo_index_symbols`, `repo_index_edges`, `autonomous_events`, `agent_runs`, `agent_tasks`, `agent_events`, `issue_history`, `autonomous_recommendations`, and `comment_markers`.

---

## Part 2 — HERO Team Architecture (Preserved Verbatim from SCALE + HERO v1.0)

### Concept

HERO is the accountable coordinator. Specialist skills are bounded roles. Shared project files are the source of truth. Stage gates prevent incomplete work from silently moving forward.

```mermaid
flowchart TD
  U[User / Product owner] --> H[HERO Orchestrator]
  H --> C[Classify request and SCALE stage]
  C --> T[Task graph + acceptance criteria]
  T --> R[Research Specialist]
  T --> P[Product Discovery]
  T --> UX[UI/UX Specialist]
  T --> ENG[Software Engineering]
  T --> QS[Quality + Security]
  T --> DEV[Automation + DevOps]
  T --> G[Launch + Growth]
  R --> H
  P --> H
  UX --> H
  ENG --> H
  QS --> H
  DEV --> H
  G --> H
  H --> K[Shared project knowledge]
  K --> V[Verified integrated deliverables]
  V --> U
```

### Core roles

| Skill | Owns | Does not own |
|---|---|---|
| HERO Orchestrator | Scope, task graph, routing, integration, gates, status | Pretending unavailable tools or independent agents exist |
| Research Specialist | Source discovery, comparison and evidence log | Making product decisions without context |
| Product Discovery | Problem framing, user needs, PRD and acceptance criteria | Choosing implementation details without engineering input |
| UI/UX Specialist | Journeys, information architecture, interaction and design system | Declaring backend behavior implemented |
| Software Engineering | Frontend/backend/API/database code and engineering notes | Self-approving high-risk security or production changes |
| Quality + Security | Test strategy, review, defect evidence, threat/privacy/accessibility checks | Claiming full compliance from a limited review |
| Automation + DevOps | CI/CD, operational workflows, observability and recovery | Deploying production or incurring costs without approval |
| Launch + Growth | Release planning, onboarding, distribution, metrics and business hypotheses | Guaranteeing revenue or manipulating users |

### Delegation rules

1. A task has one accountable owner.
2. The owner identifies dependencies and files/interfaces touched before editing.
3. Independent research, UX exploration and isolated test planning may run in parallel.
4. Shared-file edits, schema changes and API contract changes require coordination.
5. The specialist returns the completed artifact, verification evidence, open questions and handoff target.
6. HERO reviews acceptance criteria and integrates results.
7. If two specialists disagree, HERO records the alternatives, trade-offs and decision owner in `DECISIONS.md`.

### Handoff status lifecycle

`TODO → IN PROGRESS → UNDER REVIEW → APPROVED → DONE`

Use `BLOCKED` if a dependency, missing permission, missing input or tool limitation prevents progress. A blocked task must name its blocker and the action needed to unblock it.

### Execution modes

- **Native multi-agent:** use actual platform-supported sub-agents and preserve task IDs/handoffs.
- **Tools-assisted single agent:** use tools directly, keeping role boundaries and explicit review passes.
- **Chat-only:** simulate specialist perspectives sequentially. Label this as simulated work; never imply separate agents executed tasks.

### Source of truth

- Current status: `PROJECT_STATE.md`
- Tasks and ownership: `TASK_BOARD.md`
- Durable decisions: `DECISIONS.md`
- Research evidence: `RESEARCH_LOG.md`
- Stage process: `SCALE-PLAYBOOK.md`

## Hardening Notes (Current Implementation)

- **Boundaries:** `core/` remains free of Git/LLM/web SDK imports. Git adapters validate outbound URLs and external JSON shapes before use. Model adapters validate endpoint URLs and response envelopes. Scanner adapters normalize paths and mark partial/malformed output as `DEGRADED`.
- **Untrusted data flow:** Diff and metadata text enter prompts only inside escaped `<untrusted_code>` delimiters after secret redaction. Model findings pass JSON Schema validation, evidence/path/line validation, deduplication, ranking, and output sanitization before export.
- **Persistence:** SQLite WAL storage uses one serialized connection lock, versioned migrations (schema version 2 allows repeated runs for the same idempotency key), transactional final-result writes, and cascading cleanup with feedback deletion.
- **Server:** FastAPI routes return one error envelope with redacted messages. Protected routes require a bearer token, or loopback-only clients when no token is set. Webhooks enforce signatures, body size, JSON shape, and delivery deduplication; they do not yet enqueue review jobs.

## Phase 2 — Autonomous Review Intelligence

```mermaid
flowchart LR
    PR[PR / diff] --> LEDGER[File ledger + Tree-sitter + graph]
    LEDGER --> SCAN[Deterministic scanners]
    LEDGER --> ORCH[Agent orchestrator: bounded parallelism, retries, timeout, cancel]
    ORCH --> A1[Security Agent]
    ORCH --> A2[Bug Detection Agent]
    ORCH --> A3[Architecture Agent]
    ORCH --> A4[Performance Agent]
    ORCH --> A5[Test Quality Agent]
    A1 --> CONS[Consensus + dedup + confidence/severity]
    A2 --> CONS
    A3 --> CONS
    A4 --> CONS
    A5 --> CONS
    SCAN --> CONS
    MEM[(Repository memory: SQLite, redacted, TTL)] --> ORCH
    MEM --> CONS
    MEM --> REG[Regression analysis: history, security checks, API, tests]
    LEDGER --> REG
    REG --> CONS
    CONS --> EVID[Evidence validation]
    EVID --> RANK[Rank + sanitize]
    RANK --> INV[Root-cause investigation: bounded depth/tokens]
    INV --> FIX[Safe fix generation: dry-run patch]
    FIX --> ISO[Isolated temp copy + scrubbed env + related tests]
    ISO --> APPROVAL{Human approval}
    APPROVAL -->|approved| APPLY[Apply to workspace only]
    APPROVAL -->|not approved| REPORT[Report only]
    RANK --> REPORT[ReviewResult + dashboard/report]
    REPORT --> MEM
```

Key boundaries:
- `agents/` contains role prompts, strict model-output parsing, consensus, investigation, fix generation, regression analysis, memory helpers, and orchestration. `core/engine.py` remains provider-independent and calls these modules only through the existing `ModelProvider` protocol and checkpoint store.
- Only deterministic scanner findings can get `CONFIRMED`. AI findings are `LIKELY` only after evidence validation, `NEEDS_VALIDATION` for manual/low-confidence items, and `FALSE_POSITIVE` when matched to repository feedback memory.
- Fix proposals are generated from a redacted, delimiter-neutralized prompt; model output must match the finding ID and an existing workspace-relative path. The original workspace is never modified until explicit approval, and the file hash must still match the proposal baseline.
- Memory is scoped by `provider:repo_ref` SQL keys, redacted before storage, expires by TTL, and can be deleted per record or per repository. It stores no secrets or full file content.
- Background jobs and cancellation live in the local server process; review state is still persisted in SQLite.

## Phase 3 — Model Routing, Caching, and CI/CD

```mermaid
flowchart LR
    DIFF[Changed files / incremental diff] --> PC[Parse cache: bounded LRU + TTL]
    PC --> ENGINE[Review engine]
    ENGINE --> RC[(SQLite review-result cache)]
    RC -->|hit, exact inputs| RESULT[ReviewResult with cache_hit metadata]
    ENGINE --> ORCH[Bounded parallel agents]
    ORCH --> ROUTER[ModelRouter: fast/standard/deep/security]
    ROUTER --> OLL[Ollama]
    ROUTER --> OAI[OpenAI-compatible]
    ROUTER --> ANT[Anthropic]
    ROUTER --> GEM[Gemini]
    ROUTER --> MOCK[Mock / deterministic tests]
    ROUTER -.retry, jitter, fallback.-> ROUTER
    RESULT --> POLICY[CI status policy: pr-sentinel/ai-review]
    POLICY --> GH[GitHub commit status + PR comment]
    CI[GitHub Actions CI] --> GH
    CI -.separate workflow check.-> GATE[Branch protection rule]
    GH -.separate AI review context.-> GATE
    CD[GitHub Actions CD: tag -> GHCR + artifacts] --> ENV[Staging -> approval -> Production]
```

- **Language choice:** Python stays for the engine, routing, cache, server, and CI tooling; TypeScript stays for the dashboard. No extra language runtime is needed for the measured bottlenecks.
- **Routing:** `ModelRouter` selects a logical role from the prompt (security, deep, fast, standard), retries timeout/unavailable/rate-limit failures with exponential backoff and jitter, honors `Retry-After` when provided, then fails over to configured fallbacks. It records per-route requests, failures, retries, fallbacks, tokens, and latency in `stats_snapshot()`.
- **Caching:** Parse results reuse unchanged file content in a bounded LRU/TTL cache. Final completed reviews are stored in SQLite `review_result_cache` (migration 4). Cache keys include diff hash, provider/model/routing, prompt version, policy, intelligence, scanners, workspace, and review-affecting memory. Cache is skipped for resumes, scanners-only, partial runs, or when disabled.
- **Concurrency and limits:** Agent concurrency is capped by `max_parallel_agents`; background server jobs are capped by `max_concurrent_jobs` via a semaphore; retry, timeout, token, batch, scanner, fix-copy, and run limits remain enforced.
- **CI separation:** CI test workflows and the AI review workflow are separate. The `pr-sentinel/ai-review` commit status can fail from findings, partial runs, or failed/pending CI conclusions, but it can never turn a failed CI test workflow into a pass.
