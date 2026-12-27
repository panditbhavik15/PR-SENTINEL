# Project State — PR Sentinel

> Source of truth for current stage, verified facts, assumptions, risks, and next actions. Maintained by **HERO Orchestrator**.

- **Project name:** PR Sentinel
- **Project category:** AI-powered developer tooling / intelligent open-source code review platform
- **Complexity classification:** **HIGH** (untrusted code input, indirect prompt injection exposure, hybrid security scanning, multi-platform Git adapters, large-PR resumability, AI accuracy evaluation, self-hosted ops boundaries)
- **Current SCALE stage:** `S — SETUP` *(STRICT: no application code, dashboard, backend endpoints, Git integrations, or AI review engine built yet)*
- **Execution mode:** `tools-assisted single agent` *(specialist roles simulated sequentially by HERO; no separate autonomous sub-agents invoked)*
- **Budget constraint:** `₹0` additional infrastructure expenditure (Stage S–C)
- **Repository:** `https://github.com/panditbhavik15/PR-SENTINEL.git` (local workspace: `E:\PR-SENTINEL`)
- **Framework baseline:** SCALE + HERO v1.0 (preserved from `E:\SCALE-HERO-v1`; original `ARCHITECTURE.md` backed up at `framework/SCALE-HERO-ARCHITECTURE.md`)
- **Overall status:** `SETUP COMPLETE — CONDITIONAL PASS (awaiting owner license & Stage C kickoff approval)`
- **Last updated:** `2026-12-27`

## Outcome
Build an extensible, self-hostable, local-first open-source AI code review platform across GitHub, GitLab, and Bitbucket that handles large PRs with zero silent file skips, produces verified evidence-backed bug findings, and fuses deterministic OSS security scanners with AI review under strict provenance labels.

## Success Measures (Proposed Hypotheses — All Benchmarks `NOT RUN`)
- `100%` changed-file accounting (`REVIEWED` / `EXCLUDED` / `FAILED` / `PENDING`) across 500, 2,500, and 8,000-line PRs.
- `>= 98%` published AI finding evidence validity (path, line range, quoted snippet match real diff/repo).
- `<= 5%` duplicate finding leakage after deduplication.
- `100%` security findings carry explicit provenance (`CONFIRMED_SCANNER` / `AI_HYPOTHESIS` / `NEEDS_VERIFICATION`).
- `₹0` incremental infrastructure spend through Stage C MVP validation.

## Completed Work (Stage S — Setup)
- Inspected and preserved the entire SCALE + HERO v1.0 framework (all 8 core skills, 6 templates, `MASTER-PROMPT.md`, `SCALE-PLAYBOOK.md`, `RESEARCH-AND-STANDARDS.md`, `DEC-001` & `DEC-002`).
- Measured local development host (`RS-023`): Intel i5-13420H (8C/12T), `15.7 GB` RAM, Intel UHD integrated GPU (no CUDA), Python `3.14.3`, Node `v24.14.1`, Git `2.53.0`, `~100 GB` free on `E:`; missing `docker`, `ollama`, `semgrep`/`opengrep`, `gitleaks`, `trivy`.
- Completed Workstreams 1–8 deliverables: research (23 logged entries), product brief/PRD/requirements/journeys/assumptions/roadmap, technical architecture & 18-step large-PR design, data model/API/tech decisions/deployment specs, threat model/security requirements/quality strategy/risk register, benchmark plan/dataset/metrics/`NOT RUN` baseline & perf reports, open-source strategy/templates/zero-budget plan.
- Created `category-packs/ai-code-review/` with 10 portable `SKILL.md` skills, pack README, and manifest.
- Completed independent simulated QA audit and evaluated Setup Stage Gate (`SETUP-STAGE-GATE.md` → `CONDITIONAL PASS`).

## Active / Open Tasks
- `PR-022` — Setup Stage Gate review (`UNDER REVIEW` — awaiting owner confirmation of `CONDITIONAL PASS` conditions).
- Stage C tasks (`M1`–`M4`) are planned in `MVP-ROADMAP.md` and **NOT started**.

## Blockers & Open Approvals
1. **License approval required (`DEC-014`, `ASM-002`, `RSK-010`):** Owner must choose `Apache-2.0` (recommended), `MIT`, or `AGPL-3.0` before `LICENSE` is created.
2. **Stage C authorization required:** Per `MASTER-PROMPT.md` & PROMPT 01, do not start building application code until owner explicitly approves entering Stage C.
3. **Pre-implementation checks (non-blocking for docs, required in Stage C):** Verify `tree-sitter` wheel support on Python `3.14` (fallback `3.12`), inspect `opengrep/opengrep-rules` SPDX license before bundling, confirm GitHub repo visibility (`public` vs `private`).

## Key Decisions (`DECISIONS.md`)
- Preserved: `DEC-001` (portable skill format), `DEC-002` (8 core skills).
- Added: `DEC-003` (OSS local-first), `DEC-004` (narrow P0 CLI-first MVP), `DEC-005` (Python 3.11+ core), `DEC-006` (verbatim HERO arch preserved), `DEC-007` (Tree-sitter + lightweight graph, no vector DB), `DEC-008` (File-Status Ledger + clone fallback), `DEC-009` (hybrid security + Semgrep rules avoidance), `DEC-010` (`ModelProvider`: mock/Ollama/OpenAI-compat), `DEC-011` (LLM01 containment + evidence validator), `DEC-012` (SQLite→Postgres + SARIF 2.1.0), `DEC-013` (Proposed P1 Vite+React SPA), `DEC-014` (Proposed Apache-2.0 license), `DEC-015` (10-skill `ai-code-review` pack).

## Top Risks (`RISK-REGISTER.md`)
- `RSK-001`: Strong OSS incumbents (`PR-Agent`, `Kodus`) — win on completeness ledger, evidence validation, hybrid security provenance.
- `RSK-002`: CPU-only `15.7 GB` RAM dev host constrains local LLM size/speed (3B–7B quantized smoke tests only).
- `RSK-003`: Semgrep Rules License v1.0 bundling restriction (must verify `opengrep/opengrep-rules`).
- `RSK-004`: Scope explosion (mitigated by strict P0 CLI-first cutline).
- `RSK-006`: Indirect prompt injection / secret exfiltration (mitigated by architectural blast-radius limits).

## Single Next Action
**Approve the open-source license (`Apache-2.0`, `MIT`, or `AGPL-3.0`) and confirm authorization to begin Stage C — Milestone M1 (core package scaffold, local git ingestion, file classifier, File-Status Ledger, SQLite checkpoint store, and deterministic mock provider).**
