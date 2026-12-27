# MVP Roadmap — PR Sentinel

> **Owner:** `product-discovery` / `hero-orchestrator` (simulated sequentially by HERO)
> **Stage:** `S — SETUP` | **Task:** `PR-009` / `PR-019` | **Last updated:** `2026-12-27`
>
> **80/20 rule:** Every milestone is gated by observable evidence (`SCALE-PLAYBOOK.md`). No dates are fabricated — phases are sized in rough solo-contributor effort bands (wide ranges reflecting uncertainty).

## Roadmap Overview

```mermaid
flowchart LR
  S["Stage S: Setup<br/>(Current — Docs, Specs, Skills, Gate)"] --> C1["Stage C / M1:<br/>Core Engine + Local Git<br/>+ Ledger + Mock LLM"]
  C1 --> C2["Stage C / M2:<br/>Tree-sitter (Py/TS) +<br/>Grouping + Evidence Verifier"]
  C2 --> C3["Stage C / M3:<br/>Hybrid Security + SARIF +<br/>Ollama / OpenAI-compat"]
  C3 --> C4["Stage C / M4:<br/>GitHub Adapter + Action +<br/>First Real Benchmarks"]
  C4 --> A["Stage A: Automation<br/>(CI, Release, Security Checks)"]
  A --> P1["Post-MVP / P1:<br/>GitLab + Bitbucket +<br/>Server + Web UI"]
  P1 --> E["Stage L / E:<br/>v0.1 Public Launch +<br/>Community Learning Loop"]
```

## Stage S — Setup (Current Session)
- Research, PRD, requirements, architecture, large-PR design, threat model, benchmark plan, OSS strategy, 10 category-pack skills, Setup stage gate.
- **Exit gate:** `SETUP-STAGE-GATE.md`.

## Stage C — Creation (P0 MVP Vertical Slices)

| Milestone | Scope | Key Exit Evidence | Rough Effort Band |
|---|---|---|---|
| **M1 — Ingestion & Completeness Core** | Package scaffold, canonical schemas (`NormalizedDiff`, `FileStatusLedger`, `Finding`), local git/patch ingestion, file classifier (generated/lockfile/binary), SQLite checkpoint store, CLI `--dry-run`, mock LLM provider | 100% unit tests passing offline; 500/2,500/8,000-line synthetic & public diff fixtures show 100% file accounting & crash-resume parity | 1–2 focused weeks |
| **M2 — Context & Accuracy Engine** | Tree-sitter CST parsing (Python, TS/JS), enclosing symbol extraction, lightweight import/symbol graph, logical change grouping, token-budget batcher, cross-file analysis pass, deduplicator, deterministic evidence validator, categorical ranker | Seeded cross-file bug caught; fabricated file/line/snippet findings rejected 100% in tests; duplicate rate measured | 2–3 focused weeks |
| **M3 — Hybrid Security & Model Providers** | Model provider protocol (`Ollama` + opt-in `OpenAI-compatible`), prompt-injection framing + output sanitization + secret redaction, deterministic runner wrappers (`Gitleaks`, `OSV-Scanner`, `Opengrep`/user-supplied Semgrep rules), strict provenance tags, SARIF 2.1.0 + Markdown exports | SARIF validates against OASIS 2.1.0 schema; prompt-injection test fixtures fail to suppress scanner findings or leak dummy secrets; real local Ollama smoke test recorded | 2–3 focused weeks |
| **M4 — GitHub Adapter & Baseline Benchmarks** | GitHub REST adapter (PR metadata, paginated `/files`, `406` fallback to shallow git clone, idempotent comment publisher w/ `--dry-run` default), GitHub Actions workflow template, benchmark runner CLI executing `BENCHMARK-PLAN.md` | Real ~8,000-line public PR reviewed end-to-end; `BASELINE-RESULTS.md` and `PERFORMANCE-REPORT.md` populated with measured (non-fabricated) numbers; Stage C Gate evaluated | 2–3 focused weeks |

## Stage A — Automation
- Automated CI (`ruff`, `mypy`, `pytest`, schema validation, SBOM, license check, self-scan with Gitleaks/OSV-Scanner/Opengrep).
- Container image (`Dockerfile` + non-root user + Docker Compose for CLI/local stack).
- Release automation, reproducibility checks, backup/checkpoint recovery test.

## Stage L — Launch (v0.1.0 Public OSS Release)
- Owner approval on license (`LICENSE` file committed), `CODE_OF_CONDUCT.md`, `SECURITY.md`, reproducible quickstart, honest benchmark & hardware limits table in `README.md`.
- Launch checklist passed; explicit owner go/no-go approval.

## Stage E — Earning / Measurable Value (Open-Source Sustainability)
- Measure adoption (installs, stars, issues, PRs, external benchmark runs), triage feedback on false positives, iterate on top bottlenecks.

## P1 — Post-MVP Expansion (Only After P0 Passes Benchmarks & Real-User Feedback)
- GitLab MR adapter (Cloud + Self-Managed + SARIF & Code Climate JSON).
- Bitbucket adapter (Cloud + Data Center + git-clone fallback past 8k Cloud cap).
- FastAPI webhook server + HMAC validation + PostgreSQL + Redis worker queue.
- Web Review Dashboard (React/Next.js + Tailwind CSS + shadcn/ui, WCAG 2.2 AA review).
- Additional languages (Go, Java, Rust, C/C++, C#, PHP, Ruby) and optional Trivy IaC/container mode.

## P2 — Future Horizon
- Labelled feedback dataset → statistically calibrated confidence scores.
- Policy-as-code engine, multi-repo dependency graph, plugin registry, SSO/RBAC.
- Optional hosted service only if demand warrants and governance/license permits.
