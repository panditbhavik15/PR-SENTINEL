# PR Sentinel

> **Open-source, self-hostable, local-first AI code review platform** — built with **SCALE + HERO v1.0**.
>
> **Current status:** **`Stage S — SETUP COMPLETE (CONDITIONAL PASS)`**. No application code, API server, dashboard, Git integration, or AI review engine has been implemented yet. All benchmarks are **`NOT RUN`**.

## Core Differentiators
1. **Intelligent large PR review (zero silent skips):** Explicit per-file status ledger (`REVIEWED`, `EXCLUDED` with reason, `FAILED` with reason, `PENDING`), safe git-clone fallback past GitHub/GitLab/Bitbucket API caps, Tree-sitter AST parsing, dependency-aware grouping, context-aware batching, cross-file analysis, and resumable SQLite/PostgreSQL checkpoints.
2. **Evidence-backed bug detection:** Actionable findings verified deterministically against real file paths, line ranges, and code snippets — with cross-batch deduplication, severity ranking, and honest *uncalibrated* categorical confidence labels.
3. **Hybrid security review with provenance:** License-clean deterministic OSS scanners (`Gitleaks`, `OSV-Scanner`, `Opengrep`/user-supplied rules; optional `Trivy` P1) paired with AI contextual triage — strictly separating `CONFIRMED_SCANNER`, `AI_HYPOTHESIS`, and `NEEDS_VERIFICATION`, exporting **OASIS SARIF 2.1.0**.

## Planned Git Platform Support
- **P0 (MVP):** Local Git diffs + **GitHub** (Cloud / GHES / Actions).
- **P1 (Post-validation):** **GitLab** (Cloud / Self-Managed) + **Bitbucket** (Cloud / Data Center).

## Repository Map (Stage S Deliverables)

### Shared Records & Stage Gate
- `PROJECT_STATE.md` — current stage, facts, blockers, next action
- `TASK_BOARD.md` — `PR-001`–`PR-022` ownership, dependencies, acceptance criteria, evidence
- `DECISIONS.md` — `DEC-001`–`DEC-015` (framework decisions preserved verbatim)
- `RESEARCH_LOG.md` — dated sources (`RS-001`–`RS-023`) and reliability caveats
- `SETUP-STAGE-GATE.md` — Stage S gate review (`CONDITIONAL PASS`)
- `manifest.json` — framework + pack metadata

### Workstreams 1–8
- **Research:** `COMPETITOR-ANALYSIS.md`, `MARKET-RESEARCH.md`, `OPPORTUNITY-ANALYSIS.md`, `RESEARCH_LOG.md`
- **Product:** `PROJECT_BRIEF.md`, `PRD.md`, `REQUIREMENTS.md`, `USER_JOURNEYS.md`, `ASSUMPTIONS.md`, `MVP-ROADMAP.md`
- **Architecture & Large PR Pipeline:** `ARCHITECTURE.md` (includes preserved HERO team architecture), `SYSTEM-DESIGN.md`, `DATA-MODEL.md`, `API-SPECIFICATION.md`, `TECHNOLOGY-DECISIONS.md`, `DEPLOYMENT-ARCHITECTURE.md`
- **Security & Quality:** `THREAT-MODEL.md`, `SECURITY-REQUIREMENTS.md`, `QUALITY-STRATEGY.md`, `RISK-REGISTER.md`
- **Benchmarks:** `BENCHMARK-PLAN.md`, `BENCHMARK-DATASET.md`, `EVALUATION-METRICS.md`, `BASELINE-RESULTS.md` (`NOT RUN`), `PERFORMANCE-REPORT.md` (`NOT RUN` + measured hardware)
- **Open Source & Zero-Budget:** `LICENSE-RECOMMENDATION.md` (*license not yet applied — awaiting owner approval*), `CONTRIBUTING.md`, `COMMUNITY-STRATEGY.md`, `SELF-HOSTING-PLAN.md`, `CODE_OF_CONDUCT.md`, `SECURITY.md`, `.github/` templates

### Framework & Skills
- `MASTER-PROMPT.md`, `SCALE-PLAYBOOK.md`, `RESEARCH-AND-STANDARDS.md`, `framework/SCALE-HERO-ARCHITECTURE.md`
- `skills/` — 8 preserved SCALE + HERO core skills
- `templates/` — 6 preserved reusable templates
- `category-packs/ai-code-review/` — 10 domain-specific PR Sentinel skills + `README.md` + `manifest.json`

## License Status
**No license has been applied yet.** See `LICENSE-RECOMMENDATION.md` (recommends **Apache-2.0**; alternatives: MIT, AGPL-3.0).

## Security Notice
PR Sentinel is a design/setup repository at Stage S. Neither deterministic rules nor AI code review can guarantee complete vulnerability detection. Do not post sensitive data or real secrets to public issues — see `SECURITY.md`.
