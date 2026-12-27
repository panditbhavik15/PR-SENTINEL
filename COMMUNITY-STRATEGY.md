# Community Strategy — PR Sentinel

> **Owner:** `launch-growth` (simulated sequentially by HERO)
> **Stage:** `S — SETUP` | **Task:** `PR-018` | **Last updated:** `2026-12-27`
>
> **No fabricated traction claims:** Project currently has zero external users, zero stars, and zero releases (`Stage S`).

## 1. Positioning (`/coach` + Truth Mode)
PR Sentinel is **not** "yet another GPT wrapper PR bot." Our honest launch message:
> *"Open-source, local-first AI code review built for large PRs you can actually audit: zero silent skipped files, evidence-verified bugs, and deterministic + AI security findings in SARIF 2.1.0."*

## 2. Target Early-Adopter Communities
1. **Self-hosting & privacy-first engineering teams** (cannot send code to SaaS AI bots; weary of Enterprise paywalls).
2. **Open-source maintainers** handling large refactor/dependency PRs where cloud bots hit file/line caps.
3. **AppSec engineers** wanting Gitleaks + OSV-Scanner + Opengrep fused cleanly with AI triage and honest provenance tags.
4. **Local-LLM developers** running Ollama / vLLM / llama.cpp who want reproducible benchmark data on real diffs.

## 3. Highest-Leverage Distribution Assets (Zero-Budget)
1. **5-minute CLI quickstart** — runs on any local git repo with zero Docker/Postgres setup.
2. **Reproducible large-PR benchmark post** — honest numbers comparing PR Sentinel vs naïve chunking (and `PR-Agent` where feasible) on 500 / 2,500 / 8,000-line public PRs, showing both wins and limitations (including CPU-only reality!).
3. **Sample completeness-ledger PR comment** — visually proves zero silent skips (`REVIEWED` / `EXCLUDED` / `FAILED` / `PENDING`).
4. **Clean `good first issue` backlog** — e.g., new file-classifier rules, language grammars, fixture PRs, doc fixes, scanner adapters.

## 4. Extension & Plugin Strategy (Keep Core Small)
- **Git provider plugins:** `GitProviderAdapter` (`local`, `github`, then `gitlab`, `bitbucket`, future Gitea/Forgejo/Azure DevOps).
- **Model provider plugins:** `ModelProvider` (`mock`, `ollama`, `openai_compat`, future native adapters).
- **Security scanner plugins:** `SecurityScannerAdapter` (`gitleaks`, `osv-scanner`, `opengrep`, optional `trivy`, custom SARIF ingester).
- **Custom exclusion & review rules:** `.pr-sentinel.yml` repository config + custom rule packs (no untrusted executable Python plugins loaded implicitly from reviewed repos!).

## 5. Governance & Sustainability
- Transparent `DECISIONS.md` and `TASK_BOARD.md` in-repo.
- Release notes strictly separate verified capabilities from experimental/P1 features.
- Adopt `CODE_OF_CONDUCT.md` and `SECURITY.md` before accepting external PRs.
- Protect maintainer bandwidth: say "no" to scope creep until P0 benchmarks pass.
- **Stage E success signals (to measure post-launch — not targets claimed achieved):** CLI installs/clones, benchmark reproductions by third parties, external PRs/issues, GitHub stars/forks, ratio of `valid` vs `false_positive` feedback reports.
