# Competitor Analysis — AI Code Review Platforms

> **Owner:** `research-specialist` (simulated sequentially by HERO)
> **Stage:** `S — SETUP` | **Task:** `PR-004` | **Last updated:** `2026-12-27`
>
> **Evidence discipline:** All entries trace to `RESEARCH_LOG.md` (`RS-001`–`RS-008`, `RS-012`). Pricing and limits change frequently and were verified via search summaries on `2026-12-27`; re-check primary pricing/docs pages directly before public marketing claims. Unknowns are explicitly marked `Unknown`.

## 1. Summary Comparison Matrix

| Product | Git Platforms | Open Source & License | Self-Hosting | Model Provider Support | Large PR Handling | Repo Context | Bug Detection | Security Analysis | False-Positive Handling | Pricing Summary |
|---|---|---|---|---|---|---|---|---|---|---|
| **CodeRabbit** (`RS-001`) | GitHub Cloud, GHES (Ent.), GitLab.com, Self-Managed GitLab (16.x+), Bitbucket Cloud, Azure DevOps (higher tiers) | **No** (proprietary core; helper repos MIT/Apache-2.0) | Enterprise tier only (Self-Managed GitLab integration available on lower plans) | Vendor-managed (not general OSS BYOK) | File caps per review: Essentials 25, Advanced 50, Enterprise 100 (on-demand up to 500); parallel chunking harness | Cross-file context & repo rules | Inline logic/bug reviews | Code/security checks (tier-dependent) | Tuning rules, learn-from-feedback; exact FP rate Unknown | Free OSS; Essentials ~$24–$30, Team ~$48–$60, Advanced ~$72–$90 /dev/mo; Enterprise custom; credit add-ons |
| **PR-Agent / Qodo Merge** (`RS-002`) | GitHub, GitLab, Bitbucket (Cloud & Server), Azure DevOps, Gitea | **Yes** (`The-PR-Agent/pr-agent`: **MIT**; commercial Qodo Merge SaaS separate) | **Yes** (Docker, CI action, webhook server) | Multi-provider LLM config (OpenAI, Anthropic, Ollama/custom via LiteLLM) | Token-aware patch compression (`git_patch.py`): drops binaries/non-code, strips deletion-only hunks, packs by language priority; can drop minor files on huge PRs | Diff + configurable extra lines; Qodo Merge commercial adds deeper multi-repo context | `/review`, `/improve`, `/describe`, `/ask` | Configurable prompts; no unified hybrid scanner pipeline by default | Prompt/config tuning; no formal benchmarked FP guarantee in core OSS | Core OSS free; Qodo commercial tiers (exact current price Unknown — check qodo.ai) |
| **Sourcery** (`RS-003`) | GitHub, GitLab (GHES & self-managed GitLab on Ent.) | **No** (proprietary) | Enterprise tier only | BYO-LLM on Enterprise only | Auto-skips PRs over plan diff-size cap, drafts, bot PRs (`.sourcery.yaml`); metered by reviewed lines/dev/mo | Codebase rules & nightly repo scans (Team+) | AI review + refactoring heritage | Codebase security + nightly scans (Team+) | Skip rules, config; exact FP rate Unknown | Free OSS; Pro ~$12–$15, Team ~$24–$30, Scale/Max ~$48–$96+ /dev/mo; Enterprise custom |
| **Greptile** (`RS-004`) | GitHub (Cloud/GEC/GHES), GitLab (Cloud/Self-Managed/EE), Bitbucket/Gitea/Perforce (Ent.) | **No** (proprietary) | Enterprise tier (Docker Compose, air-gapped option) | Vendor-managed | Graph-backed context; exact hard line/file cap Unknown | Vector-based codebase graph (functions, classes, deps, history) | Architectural, breaking-change & logic bugs | Review-level; not advertised primarily as deterministic SAST suite | Tunable rules; exact FP rate Unknown | Pro $1/credit (unlimited seats), Core $100/mo solo, Enterprise custom; free qualified OSS |
| **Kodus** (`RS-005`) | GitHub, GitLab (Cloud & Self-Managed), Bitbucket (Cloud & DC), Azure DevOps, Forgejo | **Yes** (**AGPLv3**) | **Yes** (Docker Compose / Helm; PostgreSQL + MongoDB) | **BYOK zero markup** (OpenAI, Anthropic, Gemini, Groq, Ollama, vLLM, LiteLLM) | Unknown exact internal chunking/completeness guarantees — inspect repo directly before asserting limits | Style/rule-aware PR review; repo-graph depth Unknown | Inline bug & style review | Unknown whether deterministic SAST/secrets/SCA are first-class built-in | Custom review rules; FP benchmark Unknown | OSS self-hosted free (infra/LLM paid by user) |
| **Bito AI Code Review Agent** (`RS-006`) | GitHub, GitLab, Bitbucket (Cloud & Enterprise/Self-Hosted) | **No** (proprietary) | Yes (Docker self-hosted, Enterprise/paid) | Vendor-managed / Enterprise options | Unknown exact hard line cap | Symbol/AST indexing + Jira/Confluence context | AI review + static analyzers (Mypy, infer) | Hybrid LLM + Snyk / Whispers secret scanner | Rule filters, slash commands (`/review security`) | Free tier; Team/Pro ~$12–$15+/user/mo; Enterprise custom |
| **Graphite (Diamond / Agent)** (`RS-007`) | **GitHub only** | **No** (proprietary) | No (cloud-hosted) | Vendor-managed | Unknown exact hard line cap | Stacked-PR aware GitHub context | Low-noise logic/bug focus | Not positioned as full SAST platform | Vendor claims `<5%` negative feedback (unverified marketing claim) | Free workflow tier to Team/Diamond/Enterprise (exact Diamond price Unknown) |
| **GitHub Copilot Code Review** (`RS-008`) | **GitHub only** | **No** (proprietary) | No (cloud-hosted) | Vendor-managed (unexposed model selection) | Agentic review; context-window constrained on massive PRs; exact line cap Unknown | GitHub repo context | Agentic PR comments | Security/logic comments | Unknown FP rate | Paid Copilot plans + AI Credits (~$0.05–$5.00+ est./review) + Actions minutes |
| **Reviewdog** (adjacent OSS baseline, `RS-008`) | GitHub, GitLab, Bitbucket (CI glue) | **Yes** (**MIT**) | Yes (CLI / CI) | None (deterministic linters only) | Streams tool output; filters to added lines (`filter_mode: added`) | Delegated to external linters | Delegated to external linters | Delegated to external scanners | Diff-line scoping eliminates legacy noise | Free OSS |

## 2. Facts vs. Assumptions vs. Unknowns

### FACTS (verified `2026-12-27`)
- **Open-source self-hostable multi-platform competitors already exist.** `The-PR-Agent/pr-agent` (MIT) and `Kodus` (AGPLv3) both support GitHub, GitLab, and Bitbucket with self-hosting and BYOK/local LLM options. **Truth-mode conclusion:** "Open-source + multi-platform + Ollama" alone is **NOT** a unique differentiator.
- **Commercial tools monetize self-hosting and large-PR capacity.** CodeRabbit, Sourcery, and Greptile gate full self-hosting behind Enterprise contracts and cap or meter review volume (25–100 files on CodeRabbit plans; reviewed-line quotas and auto-skipping on Sourcery).
- **Platform APIs themselves constrain large PRs.** GitHub's unified diff returns `406` above ~300 files (file list endpoint caps at 3,000), GitLab defaults to 1,000 files / 50,000 lines / 200 KB patch, and Bitbucket Cloud caps PR diffs at 200 files / 8,000 lines total / 100 KB per file (`RS-009`–`RS-011`). An 8,184-line PR literally exceeds Bitbucket Cloud's total PR line cap!
- **Deterministic + AI hybrid is under-served in OSS.** Bito (proprietary) bundles static analysis + secret scanning with AI review. Most OSS AI reviewers treat SAST, secret detection, and dependency scanning as optional external CI tools rather than a unified, provenance-tagged finding pipeline.
- **Semgrep's rule license split creates a real OSS packaging trap.** Semgrep CE's engine is LGPL-2.1, but default `semgrep-rules` carry the Semgrep Rules License v1.0, which restricts redistribution in competing commercial/SaaS offerings. Opengrep exists specifically as an LGPL-2.1 alternative (`RS-012`).

### ASSUMPTIONS (require validation)
- `A-COMP-1`: Teams running self-hosted AI reviewers hit silent truncation / skipped files on PRs >2,500 lines and lack an auditable per-file manifest (`REVIEWED` / `EXCLUDED` / `FAILED` / `PENDING`).
- `A-COMP-2`: Maintainers care more about *measured* precision/noise reduction and deterministic-vs-AI provenance labels than about raw comment volume or slash-command count.

### UNKNOWNS (must inspect primary repos/issues during Creation or re-validation)
- Exact current open-issue patterns on `The-PR-Agent/pr-agent` and `Kodus` regarding large PRs (>8k lines), hallucinated line numbers, and local 7B–14B model quality.
- Exact internal architecture of Kodus for chunking, deduplication, and SAST integration.
- Current pricing of Qodo Merge commercial tiers and Graphite Diamond.
- Independent third-party precision/recall comparisons on identical large PRs (>8,000 lines) — **no reliable public benchmark exists yet specifically for 8k+ line PRs.**

## 3. Developer Feedback Patterns & Common Failure Modes

Across public discussions and documentation summaries (`RS-002`, `RS-003`, `RS-016`):
1. **Silent skips and truncation:** Diffs beyond plan caps or token ceilings either skip entirely (Sourcery) or silently drop lower-priority files during compression (PR-Agent).
2. **Noise and alert fatigue:** Style nits, low-context speculation, and duplicate comments drive developers to mute or ignore AI reviewers.
3. **Unverified line numbers & hallucinated evidence:** Models cite wrong lines, misread deletions as additions, or suggest fixes referencing nonexistent symbols.
4. **Cost & data-egress friction:** Per-seat cloud subscriptions ($24–$90/dev/mo) plus proprietary self-hosting gates block privacy-sensitive orgs and ₹0 open-source teams.
5. **Security theater:** Mixing speculative LLM warnings with deterministic scanner findings without distinguishing certainty undermines trust.

## 4. Honest Truth-Mode Positioning Verdict

PR Sentinel **cannot** win by copying Kodus or PR-Agent's feature list. Its credible, defensible wedge is the intersection none of the OSS incumbents lead with cleanly:
1. **Auditable, completeness-tracked large PR processing** (never silently skip a file; explicit status ledger + resumable state + git-clone fallback past API limits).
2. **Evidence-validated, low-noise bug review** (verify file/line/snippet exist in diff, deduplicate cross-batch findings, measure precision/recall on an open benchmark — never fake calibrated confidence scores).
3. **Strict hybrid deterministic + AI security pipeline** (provenance labels separating `CONFIRMED_SCANNER` from `AI_HYPOTHESIS` and `NEEDS_VERIFICATION`, exporting OASIS SARIF 2.1.0, using license-clean OSS scanners).
4. **Local-first, zero-cost-core open source** (runs offline via Ollama/local models, with replaceable providers, and honest hardware expectations).
