# Project Brief — PR Sentinel

> **Owner:** `product-discovery` (simulated sequentially by HERO)
> **Template:** `templates/project-brief.md` | **Stage:** `S — SETUP` | **Task:** `PR-002` / `PR-008` | **Last updated:** `2026-12-27`

- **Project name:** PR Sentinel
- **One-sentence idea:** An extensible, self-hostable, open-source AI code review platform that reviews large pull/merge requests with zero silent file skips, verifies evidence-backed bug findings, and fuses deterministic security scanners with AI analysis across GitHub, GitLab, and Bitbucket.
- **Problem to solve:** Existing code review tools skip or silently truncate large pull requests (the motivating incident: an 8,184-line PR was skipped by a 2,500-line cap), drown developers in unverified false positives, mix speculative LLM warnings with real scanner alerts, and gate self-hosting behind Enterprise paywalls.
- **Target users:**
  1. Individual developers.
  2. Open-source maintainers.
  3. Software engineering teams (including monorepo / large-repo teams).
  4. Security / AppSec engineers.
  5. Organizations requiring self-hosted / local-AI multi-platform reviews.
- **Main user outcome:** Developers receive complete, trustworthy, auditable review feedback on small and large PRs/MRs—knowing *exactly* which files were reviewed, excluded, failed, or pending—without exposing private source code to external SaaS.
- **Product category:** AI-powered developer tooling / intelligent code review (open-source platform). **Complexity classification:** **HIGH** (untrusted code input, indirect prompt injection exposure, security scanning, multi-platform Git adapters, large-PR concurrency/resumability, AI reliability evaluation, and self-hosted operational boundaries — per `SCALE-PLAYBOOK.md` criteria).
- **Platform:** CLI + provider-independent Python review engine + CI Action first (P0); FastAPI webhook server + web dashboard (P1); supports GitHub (P0), GitLab (P1), Bitbucket (P1).
- **Required features (three core differentiators):**
  1. **Intelligent large PR review** — zero silent skips, explicit per-file status ledger (`REVIEWED` / `EXCLUDED` / `FAILED` / `PENDING`), AST-aware parsing, dependency-aware grouping, context-aware batching, cross-file analysis, resumable processing, partial-result reporting.
  2. **Accurate bug detection** — evidence-validated findings (verified file, line range, snippet), deduplication, severity ranking, false-positive reduction, non-misleading confidence labels.
  3. **Advanced hybrid security review** — deterministic OSS scanners (Opengrep/Semgrep CE engine caveat handled, Gitleaks, OSV-Scanner, Trivy optional) + AI analysis, with strict provenance labels (`CONFIRMED_SCANNER` / `AI_HYPOTHESIS` / `NEEDS_VERIFICATION`) and SARIF 2.1.0 output.
- **Features explicitly out of scope (MVP / non-goals):**
  - Closed-source SaaS / hosted multi-tenant billing platform.
  - Executing untrusted repository code (tests/builds/hooks) in the main process.
  - Guaranteeing 100k+ changed-line review limits or complete security detection before benchmarks prove limits.
  - Polished React/Next.js web dashboard in P0 before CLI/engine accuracy is proven.
  - Claiming LLM confidence numbers are statistically calibrated probabilities without labelled calibration data.
- **Data handled:** Untrusted repository source code, git diffs, PR/MR metadata, review comments, scanner alerts, webhook signatures, and scoped Git/model tokens (treated as confidential secrets; minimized and never logged).
- **External services or integrations:** GitHub (P0), GitLab (P1), Bitbucket (P1); local Ollama / llama.cpp (P0); optional user-configured OpenAI-compatible APIs (P0 adapter, opt-in only, disabled by default).
- **Preferred technology:** Evaluated in `TECHNOLOGY-DECISIONS.md` (candidates: Python, FastAPI, Tree-sitter, PostgreSQL/SQLite, Redis/worker queue, Ollama, Opengrep/Semgrep CE, Gitleaks, OSV-Scanner, Docker, Next.js/React/Tailwind/shadcn/ui for P1 UI).
- **Budget or service constraints:** **₹0 additional infrastructure expenditure** for Stage S and Stage C initial development (local dev, OSS dependencies, local inference, free public-repo CI allowances). No paid APIs/cloud resources without explicit owner approval.
- **Deadline or milestone:** No external hard deadline supplied; stage-gated by SCALE evidence (`S -> C -> A -> L -> E`).
- **Monetization or value objective (Stage E framing):** Open-source adoption, contributor ecosystem, benchmark credibility, privacy-safe self-hosting, and measurable reduction in skipped large PRs and noisy review comments. Hosted offerings remain optional future hypotheses only.
- **Existing documents, designs or repository:** `https://github.com/panditbhavik15/PR-SENTINEL.git` (empty repo initialized locally at `E:\PR-SENTINEL` with SCALE + HERO v1.0 framework copied from `E:\SCALE-HERO-v1`).
- **What would make the first version successful?** Reproducibly reviewing a real ~8,000-line public PR end-to-end with zero silent file skips (100% accounted file-status ledger), verified line/snippet evidence (zero fabricated citations in published findings), separated deterministic vs AI security output in SARIF 2.1.0 + Markdown, and published honest benchmark metrics (including latency/hardware limits and failure modes).
