# Market Research — Open-Source AI Code Review

> **Owner:** `research-specialist` (simulated sequentially by HERO)
> **Stage:** `S — SETUP` | **Task:** `PR-004` / `PR-005` / `PR-006` | **Last updated:** `2026-12-27`
>
> **No fabricated market statistics:** No TAM/SAM/SOM dollar figures are cited here because no audited primary market report was inspected directly. Statements below distinguish verified facts, structural drivers, and assumptions to validate.

## 1. Market Reality Check (Truth Mode)

### Verified Structural Facts
- **Category maturity:** AI code review is already crowded with well-funded proprietary SaaS leaders (CodeRabbit, Greptile, Sourcery, Bito, Graphite, Qodo Merge, GitHub Copilot Code Review) **and** active open-source challengers (`The-PR-Agent/pr-agent` [MIT], `Kodus` [AGPLv3], `Reviewdog` [MIT]) (`RS-001`–`RS-008`).
- **Pricing anchor:** Commercial SaaS plans typically run **$12–$90/developer/month** or usage credits ($1/credit on Greptile; variable AI credits + Actions minutes on GitHub Copilot Code Review), with **self-hosting and GHES/self-managed GitLab often gated to Enterprise contracts** (`RS-001`, `RS-003`, `RS-004`, `RS-008`).
- **Free OSS wedge exists commercially:** CodeRabbit, Sourcery, and Greptile all offer free tiers for public OSI-licensed OSS repos (`RS-001`, `RS-003`, `RS-004`), which means public OSS repos *already* have zero-dollar cloud options — *if* they accept sending diffs to third-party servers and accepting file/line caps.
- **Platform diff ceilings are real:** GitHub (300 files unified diff / 3,000 files API), GitLab (1,000 files / 50k lines default), and Bitbucket Cloud (200 files / 8k lines PR cap) enforce hard API limits (`RS-009`–`RS-011`).
- **Cognitive baseline:** The SmartBear/Cisco study found human inspection effectiveness drops sharply past **200–400 LOC** per session (`RS-016`). Large PRs overwhelm both humans and naïve single-prompt AI reviewers.
- **Benchmarking is maturing:** Public review-evaluation benchmarks now exist (`AACR-Bench`, GitHub `ReviewBench`, `CodeReviewBench` — `RS-019`), shifting buyer scrutiny from demos to measured precision, recall, and developer-acceptance rates.

## 2. Target User Segments & Real Pain Points

| Segment | Current Workaround | Primary Pain | Willingness to Self-Host | Key Adoption Trigger |
|---|---|---|---|---|
| **Individual devs / OSS maintainers** | Free CodeRabbit/Sourcery on public repos, manual review, Reviewdog + linters | Rate/size caps, noisy comments, vendor lock-in | Low-Medium (CLI / GitHub Action preferred over Docker stack) | Zero-setup CLI / Action that runs locally or with free/local model, low noise |
| **Engineering teams (5–100 devs)** | Paid SaaS PR bots + linters + human review | Seat cost scales fast ($24–$90/dev/mo), alert fatigue, skipped large refactors/migrations | Medium-High (Docker Compose) | Measurably fewer false positives + handles big PRs transparently |
| **Security-conscious / regulated orgs** | Enterprise SAST (Semgrep/CodeQL/Trivy), blocked SaaS AI bots, manual AppSec review | Cannot send private source code to external SaaS; Enterprise self-hosting is expensive | **Very High** (local inference / air-gapped VPC) | Zero external egress + deterministic SAST/secret/SCA + SARIF 2.1.0 + provenance labels |
| **Multi-platform orgs (GitHub + GitLab + Bitbucket)** | Separate tools per host or lowest-common-denominator CI scripts | Inconsistent review quality, fragmented policies | High | One core engine, uniform review schema across all 3 Git platforms |
| **Large-repo / monorepo teams** | Split PRs manually, rely on CI linters, skip AI bots on large PRs | Tools skip PRs >2,500 lines or silently drop files during token compression | High | Explicit per-file ledger, generated-file filtering, resumable batching |

## 3. Why Simply Raising a Line Limit Fails (`/unlearn` + ELI10)

> **ELI10:** Imagine someone hands you an 8,184-line novel-sized diff and says "find the typos and plot holes." If you just glue the whole book onto one giant poster (raising the line limit), you miss subtle plot holes across chapters, forget page 12 by the time you reach page 200, waste hours reading copied boilerplate (generated files/lockfiles), and guess line numbers when your eyes blur. A better reviewer first throws out the phonebook pages (lockfiles/generated code — while writing down *why* they were skipped), groups the chapters by storyline (dependency & symbol grouping), reads each storyline with the dictionary open (repository context), checks cross-chapter consistency, and double-checks every flagged typo against the actual page before writing a note.

Technical failure modes of naïve "raise the limit" designs:
1. **Upstream API truncation:** Bitbucket Cloud stops at 8,000 lines; GitHub unified diff returns `406` past ~300 files (`RS-009`, `RS-011`). No prompt size increase fixes a truncated payload.
2. **Context-window dilution ("lost in the middle"):** Packing unrelated lockfiles, snapshots, and business logic degrades bug detection accuracy and blows past local 7B–14B practical context budgets (typically 8k–32k tokens on consumer RAM/VRAM before KV cache spills to slow memory — `RS-015`).
3. **Token/latency blow-up:** On CPU-only hardware (measured locally: i5-13420H, 15.7 GB RAM, Intel UHD — `RS-023`), processing 8k lines sequentially without filtering and batching can take tens of minutes or OOM.
4. **Silent omission:** Without a per-file completeness ledger, users *assume* skipped files were reviewed cleanly — a dangerous false sense of safety.
5. **Cross-file blind spots:** Naive fixed-line chunking cuts functions in half and isolates callers from callees, missing contract mismatches and regression bugs.

## 4. Assumptions & Validation Plan

| ID | Assumption | How to Validate (Stage C / E) |
|---|---|---|
| A-MKT-1 | Enough developers experience silent skips on PRs >2,500 lines to value a completeness ledger | Inspect open issues on PR-Agent/CodeRabbit/Kodus + run informal feedback survey with 10+ maintainers/engineers |
| A-MKT-2 | Security-focused teams prefer hybrid deterministic + AI findings with strict provenance over pure LLM security comments | Share prototype output format (SARIF + Markdown ledger) with 5 AppSec/backend engineers |
| A-MKT-3 | A local-first CLI mode attracts far more early contributors/testers than requiring Docker + Postgres + Redis on day 1 | Track onboarding completion time and GitHub stars/issues on CLI-first MVP vs server setup |

## 5. Unknowns
- Market share breakdown between CodeRabbit, GitHub Copilot Code Review, Qodo Merge, and open-source self-hosters (`Unknown`).
- Exact retention rate of teams switching from SaaS AI reviewers to self-hosted OSS tools (`Unknown`).
- Real-world acceptance threshold for local 7B vs 14B/32B model latency on PR reviews (`Unknown` — must be measured in Stage C benchmarks).
