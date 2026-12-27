# Opportunity Analysis — PR Sentinel

> **Owner:** `research-specialist` / `hero-orchestrator` (simulated sequentially by HERO)
> **Stage:** `S — SETUP` | **Task:** `PR-004` / `PR-005` / `PR-006` / `PR-007` | **Last updated:** `2026-12-27`

## 1. Honest Gap Analysis (Truth Mode + `/8020`)

Where existing solutions leave **real, defensible room** for PR Sentinel:

| Gap | Current State in Ecosystem | Opportunity for PR Sentinel | Risk / Reality Check |
|---|---|---|---|
| **1. Auditable completeness on large PRs** | Sourcery auto-skips over plan caps; CodeRabbit caps 25–100 files/review unless paying credits; PR-Agent drops minor files silently during token compression (`RS-001`–`RS-003`). | Guarantee **zero silent skips**: every changed file gets `REVIEWED`, `EXCLUDED (reason)`, `FAILED (reason)`, or `PENDING`, backed by local git-clone ingestion past API limits and resumable checkpoints. | Requires real Tree-sitter + batching + checkpoint engineering; cannot claim 100k+ line support without reproducible benchmarks. |
| **2. Hybrid deterministic + AI security with provenance** | Bito (closed-source) integrates static/secret scanners; most OSS AI reviewers rely on raw LLM prompts without separating verified scanner hits from LLM guesses (`RS-002`, `RS-005`, `RS-006`). | Ship a license-clean deterministic layer (**Opengrep/Semgrep CE engine caveat handled**, **Gitleaks**, **OSV-Scanner**, **Trivy**) fused with AI triage, strictly labelled `CONFIRMED_SCANNER` / `AI_HYPOTHESIS` / `NEEDS_VERIFICATION`, exporting **SARIF 2.1.0**. | Must never bundle Semgrep proprietary rules (`RS-012`); must never claim complete security detection. |
| **3. Measured precision & evidence validation** | Noise and false positives are the #1 complaint (`RS-016`). Most OSS tools don't validate cited lines/snippets against the actual diff or track benchmarked P/R/F1. | Deterministic **evidence verifier** (drops/downgrades any finding whose file, line range, or quoted snippet doesn't match the real diff/file), dedup across batches, severity ranking, plus open reproducible benchmark harness (`BENCHMARK-PLAN.md`). | Small local models (3B–7B) produce weaker recall/precision than frontier APIs; honest benchmarks will expose that gap — embrace it transparently! |
| **4. Truly portable OSS core (no Enterprise paywall on self-hosting)** | Commercial leaders gate self-hosting & self-managed Git behind Enterprise pricing. Existing OSS `Kodus` uses AGPLv3 + multi-DB stack (Postgres + MongoDB); `PR-Agent` uses MIT. | **CLI-first, zero-SaaS-dependency, Apache-2.0 recommended core** (pending owner approval in `LICENSE-RECOMMENDATION.md`) with clean provider & model plugin boundaries — start SQLite-capable locally, scale to Postgres/queue only when running server mode. | Apache-2.0 allows others to host PR Sentinel commercially (trade-off vs AGPL-3.0; documented in `LICENSE-RECOMMENDATION.md`). |

## 2. Where PR Sentinel Should *NOT* Compete (Non-Goals / `/unlearn`)

1. **Do not compete with CodeRabbit/Graphite on polished SaaS dashboards first.** A slick web UI before accurate, repeatable CLI/engine reviews wastes the 80/20 budget.
2. **Do not compete on "most slash commands" or auto-generating PR memes/summaries/changelogs in MVP.** Stay laser-focused on **large PR completeness, real bug detection, and hybrid security**.
3. **Do not support 20 languages, 3 Git providers, and 10 LLM backends on Day 1.** Prove the core engine on **local git diff + GitHub adapter + 2 languages (Python, TypeScript/JavaScript) + Ollama / OpenAI-compatible endpoint** first; add GitLab, Bitbucket, and more languages strictly after P0 passes benchmarks.
4. **Do not build a proprietary vector DB or execute untrusted repo code.** Tree-sitter CST + lightweight symbol/import dependency graph + deterministic scanners beat heavy RAG infrastructure for MVP (`/lindy` + `Future you`).

## 3. `/coach` Assessment — Adoption & Sustainability Risks

- **Brutal truth:** Getting individual developers to abandon free cloud CodeRabbit on public OSS repos is hard *unless* PR Sentinel delivers something visibly better in under 5 minutes: e.g., **"Run `pr-sentinel review` locally on that 8,184-line PR that got skipped — zero cloud upload, full file-status ledger, confirmed secrets/SAST hits, and verified bug evidence."**
- **Distribution edge:** A reproducible **benchmark report** comparing PR Sentinel vs naïve chunking vs PR-Agent on real public 500 / 2,500 / 8,000-line PRs is the highest-leverage open-source marketing asset (honest numbers, even where local 7B lags cloud models).
- **Contributor friendliness:** Strict provider-agnostic Python core + clear `category-packs/` plugin docs + easy `pytest` offline suite + zero paid keys needed to contribute.
- **Burnout risk:** Supporting GitHub + GitLab + Bitbucket webhooks, self-hosted DB ops, Next.js dashboard, and custom AI prompts simultaneously as a solo maintainer is a classic graveyard. Keep **MVP CLI + GitHub Action first**, optional server/UI in P1.

## 4. Recommended Strategic Bet (80/20)

| Horizon | Focus | Rationale |
|---|---|---|
| **MVP (P0)** | Provider-independent Python review engine + local git / GitHub adapter + Python & JS/TS Tree-sitter parsing + completeness ledger + evidence verifier + Gitleaks/OSV-Scanner/Opengrep-compatible SARIF adapter + Ollama / OpenAI-compatible adapter + CLI & Markdown/JSON/SARIF output + reproducible benchmark harness | Fastest path to test **all 3 differentiators** at ₹0 cost on real 8,184-line PRs. |
| **P1 (Post-validation)** | GitLab MR adapter, Bitbucket Cloud/DC adapter, FastAPI webhook server + persistent SQLite/PostgreSQL job store + worker queue + resumable web UI review dashboard + Go/Java/Rust grammars | Adds multi-platform server/UI **only after** core accuracy and large-PR completeness are proven. |
| **P2 (Future)** | Org policies, feedback-driven precision tuning, custom rule packs, Trivy IaC/container mode, optional enterprise SSO/RBAC, optional hosted edition if ever requested | Sustainable expansion driven by real community pull. |
