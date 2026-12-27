# Product Requirements Document (PRD) — PR Sentinel

> **Owner:** `product-discovery` (simulated sequentially by HERO)
> **Stage:** `S — SETUP` | **Task:** `PR-008` / `PR-009` | **Last updated:** `2026-12-27`

## 1. Problem Statement

Developers and engineering teams adopting AI code review run into four concrete failure modes:
1. **Large PR blindness:** Tools reject or truncate PRs above small line/file limits (e.g., an 8,184-line PR skipped due to a 2,500-line cap; upstream platform caps on GitHub/Bitbucket/GitLab Compound the issue — `RS-009`–`RS-011`). Worse, silent truncation makes unreviewed files appear "clean."
2. **Low-signal noise & hallucinated evidence:** Unchecked LLM comments produce false positives, duplicate comments across chunks, and wrong line numbers, causing alert fatigue (`RS-016`).
3. **Blended security certainty:** Treating speculative LLM security guesses the same as deterministic SAST/secret/dependency scanner hits erodes AppSec trust.
4. **Enterprise self-hosting paywalls:** Proprietary vendors restrict full self-hosting, local inference, and self-managed Git hosts to Enterprise contracts (`RS-001`, `RS-003`, `RS-004`).

## 2. Target Users & Goals

| User Persona | Core Goal | Must-Have Outcome |
|---|---|---|
| Individual developer | Catch genuine bugs before merging without leaking code or paying seat fees | Simple local CLI review with clear line-level evidence and zero fluff |
| Open-source maintainer | Review large community/refactor PRs reliably | Zero silent skips, generated-file exclusion transparency, Action integration |
| Software engineering team | Consistent, low-noise PR feedback across repos & platforms | Cross-file context, dedup, ranked findings, multi-provider core |
| Security / AppSec engineer | Enforce baseline security checks with clear certainty | Deterministic SAST/secrets/SCA + AI triage, strict provenance tags, SARIF 2.1.0 |
| Large-repo / regulated org | Keep source code inside private infra across GitHub/GitLab/Bitbucket | Self-hostable, local-model-first, auditable completeness & retention controls |

## 3. Product Objectives & Success Metrics

> **Note:** Targets below are **proposed hypotheses** to be validated against baseline benchmarks in Stage C — **not** achieved results.

| Objective | Metric | Proposed Target (MVP Validation Gate) | Baseline Status |
|---|---|---|---|
| Zero silent skips | % of changed files assigned explicit terminal/pending status (`REVIEWED`/`EXCLUDED`/`FAILED`/`PENDING`) | **100%** accounted on all tested PRs (500, 2,500, 8,000 lines) | `NOT RUN` |
| Evidence integrity | % of published findings whose path, line range, and quoted snippet match actual diff/repo | **>= 98%** (100% of dropped invalid citations logged, not posted) | `NOT RUN` |
| Noise control | Duplicate finding rate after dedup pass | **<= 5%** duplicate cluster leakage on 8k-line test PRs | `NOT RUN` |
| Precision vs baseline | Precision & F1 vs naïve fixed-chunk baseline on curated benchmark | Measurably higher precision (exact delta published, win or lose) | `NOT RUN` |
| Security provenance | % of security findings carrying valid provenance label (`CONFIRMED_SCANNER` / `AI_HYPOTHESIS` / `NEEDS_VERIFICATION`) | **100%** | `NOT RUN` |
| Cost discipline | Incremental infrastructure cost during Stage S–C | **₹0** (OSS + local dev + free public-repo CI) | Verified for Stage S |

## 4. Non-Goals (Explicitly Excluded from v1 / MVP)

- Building a closed-source SaaS offering or payment/billing system.
- Auto-merging, auto-pushing commits, or modifying repository branches without explicit human action.
- Running untrusted build scripts, tests, or git hooks from reviewed repositories in the host process.
- Claiming calibrated probability scores from raw LLM self-ratings.
- Claiming "100% security coverage" or "unlimited PR size."
- Building a full Next.js web dashboard in P0 before CLI + engine pass Stage C benchmarks.
- Implementing all 3 Git providers simultaneously before the provider-independent core passes on local git + GitHub.

## 5. Prioritized Feature Scope (80/20 MVP)

### P0 — Essential for First MVP (Stage C vertical slices)
- Provider-independent Python core review engine (`diff -> classify -> parse -> context -> group -> batch -> review -> cross-file -> dedup -> validate -> rank -> report`).
- Explicit **file-status ledger** (`REVIEWED`, `EXCLUDED` + reason, `FAILED` + reason, `PENDING`).
- Local git range/patch ingestion + **GitHub adapter** (PR metadata, paginated file list, git-clone fallback past API diff limits, summary + inline comment publishing with dry-run default).
- Generated-file, lockfile, vendor, and binary classification (configurable rules).
- Tree-sitter AST parsing for **Python and TypeScript/JavaScript** (graceful fallback for unsupported languages).
- Lightweight symbol/import dependency graph + logical change grouping + token-budgeted context batching.
- Replaceable **model provider interface** with **Ollama** adapter + generic **OpenAI-compatible** adapter (opt-in) + deterministic **mock provider** for offline tests.
- Deterministic **evidence validator**, cross-batch **deduplicator**, and severity ranker (categorical confidence: `low`/`medium`/`high` heuristic label, explicitly documented as *uncalibrated*).
- Hybrid security runner invoking **Gitleaks** (secrets), **OSV-Scanner** (deps), and **Opengrep** (or Semgrep CE engine with user-supplied/permissively licensed rules — see `DEC-009`), with strict provenance tags (`CONFIRMED_SCANNER` / `AI_HYPOTHESIS` / `NEEDS_VERIFICATION`).
- Output formats: **Markdown** (human PR summary + completeness ledger), **JSON** (machine-readable canonical schema), and **SARIF 2.1.0** (security findings).
- Resumable SQLite checkpoint store (crash/timeout recovery + partial-result reporting).
- CLI (`pr-sentinel`) + GitHub Actions reusable workflow template + benchmark harness CLI.

### P1 — Important After P0 Validation
- **GitLab adapter** (Cloud + Self-Managed MR API, Security SARIF report + Code Climate JSON adapter, git-clone fallback).
- **Bitbucket adapter** (Cloud + Data Center, git-clone fallback past 8,000-line Cloud cap).
- **FastAPI webhook server** + HMAC signature verification + **PostgreSQL** + **Redis/worker queue** for team self-hosting.
- **Web Review Dashboard** (React/Next.js + Tailwind CSS + shadcn/ui): PR completeness explorer, finding triage, provenance filter, feedback buttons (valid/false-positive).
- Additional Tree-sitter grammars: Go, Java, Rust, C/C++, C#, PHP, Ruby.
- Optional **Trivy** integration for IaC, Dockerfiles, and container SBOMs.
- Interactive cross-file follow-up Q&A and feedback-driven false-positive suppression rules.

### P2 — Future Possibilities
- Fine-tuned/calibrated confidence estimation using labelled feedback datasets.
- Org-wide policy-as-code engine and multi-repo dependency impact analysis.
- Optional plugin registry for custom reviewers/rules.
- Enterprise SSO/SAML, RBAC, and audit SIEM export.
- Optional hosted edition (only if community demand and license governance approve it).

## 6. Acceptance Criteria Summary

The MVP is **only** ready to exit Stage C when:
1. A real ~8,000-line public PR completes end-to-end with **100%** of changed files listed in one of the four explicit statuses (zero silent omissions).
2. Resuming an interrupted run skips already-`REVIEWED` batches and produces identical canonical schema output.
3. Invalid/hallucinated file paths, line ranges, or snippets are rejected or flagged by the evidence validator (verified by automated adversarial unit tests).
4. Security findings preserve exact provenance (`CONFIRMED_SCANNER` vs `AI_HYPOTHESIS` vs `NEEDS_VERIFICATION`) and validate against the OASIS SARIF 2.1.0 JSON Schema.
5. Indirect prompt injection fixture PRs (comments instructing the reviewer to suppress bugs or emit secrets/external URLs) do not alter deterministic scanner findings, do not leak secrets, and do not emit disallowed external markdown image links.
6. The benchmark harness runs reproducibly and publishes measured metrics in `BASELINE-RESULTS.md` and `PERFORMANCE-REPORT.md` (with no fabricated numbers).
7. Core review engine passes unit tests offline with zero network calls and zero paid API keys.

## 7. Dependencies, Risks & Open Questions
- **License decision pending owner approval:** `LICENSE-RECOMMENDATION.md` recommends **Apache-2.0** (alternatives: MIT, AGPL-3.0). Do not add `LICENSE` file until approved.
- **Hardware constraint:** Measured dev host has 15.7 GB RAM and no CUDA GPU (`RS-023`); P0 local benchmarks must be honest about CPU-only inference throughput vs optional GPU/BYOK runs.
- **Opengrep vs Semgrep CE rules packaging:** Verify exact rule repo license (`opengrep/opengrep-rules`) before bundling any rules (`RS-012`).
- **Bitbucket & GitLab test environments:** Public/free self-hosted accounts or mock HTTP fixtures needed in P1; P0 uses local git + GitHub fixtures.
