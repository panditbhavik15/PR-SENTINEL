# Decision Log

Record one decision per section. Do not overwrite previous decisions; supersede them with a new entry.

## DEC-001 — Portable skill format
- Date: 2026-12-25
- Status: Accepted
- Decision: Use one folder per skill with `SKILL.md` and only common `name` and `description` frontmatter in the core kit.
- Context: The kit must be usable across more than one AI environment.
- Alternatives: Tool-specific agent configuration as the only format.
- Rationale: A minimal common format makes the workflow more portable; tool-specific extensions can be added later.
- Consequences: A platform may need a separate adapter or installation step to discover and execute the skill.

## DEC-002 — Start with a compact core skill set
- Date: 2026-12-25
- Status: Accepted
- Decision: Begin with eight core skills and expand category packs when actual projects require them.
- Rationale: Reduces duplication, context overhead and unused role definitions.

---

## DEC-003 — Open-source, self-hosted, local-first distribution
- Date: 2026-12-27
- Status: Accepted
- Decision owner: Product Owner / HERO Orchestrator
- Context: Commercial competitors gate self-hosting behind Enterprise contracts (`RS-001`, `RS-003`, `RS-004`). Product prompt explicitly directs open-source, self-hosted, local-AI-first distribution.
- Alternatives: Closed-source SaaS; open-core SaaS requiring cloud inference.
- Selected option: Open-source, self-hostable, local-first platform; hosted services remain optional future hypotheses only.
- Rationale: Serves privacy-sensitive teams, OSS maintainers, and zero-budget development without vendor lock-in.
- Consequences: Revenue/hosting is not a P0 concern; adoption and contributor sustainability drive Stage E.

## DEC-004 — Narrow P0 MVP (CLI + Local Git + GitHub + Py/TS-JS) before multi-platform server/UI
- Date: 2026-12-27
- Status: Accepted (pending owner confirmation to enter Stage C)
- Decision owner: HERO Orchestrator
- Context: Supporting GitHub, GitLab, Bitbucket, 10+ languages, FastAPI, Postgres, Redis, and a web UI simultaneously risks solo-maintainer failure and delays testing the core differentiators (`RSK-004`).
- Alternatives: Full multi-platform server + dashboard in v0.1; CLI-only forever.
- Selected option: P0 builds the provider-independent Python review engine, local git + GitHub adapter, Py/TS-JS Tree-sitter, CLI/GitHub Action, and benchmark harness; P1 adds GitLab, Bitbucket, webhook server, and dashboard once P0 passes benchmarks.
- Rationale: 80/20 fastest proof of large-PR completeness, bug-detection accuracy, and hybrid security at ₹0 cost.
- Consequences: GitLab/Bitbucket and web UI are explicitly deferred to P1, while core interfaces stay strictly provider-agnostic.

## DEC-005 — Core language: Python 3.11+ (verify 3.14 wheel matrix; CI pinned to 3.12 initially)
- Date: 2026-12-27
- Status: Accepted
- Decision owner: Software Engineering (simulated)
- Context: Evaluated Python, TypeScript/Node, Go, Rust (`TECHNOLOGY-DECISIONS.md`). Host runs Python 3.14.3 (`RS-023`).
- Alternatives: TypeScript/Node (monolithic with P1 UI); Go/Rust (single binary, lower RAM).
- Selected option: Python 3.11+ with C-backed `py-tree-sitter` and `git` CLI subprocesses. Verify wheel support on Python 3.14 before Stage C coding; pin CI to Python 3.12 initially.
- Rationale: Fastest ecosystem for AST parsing, JSON Schema, LLM evaluation, and security CLI orchestration; zero dual-language overhead in P0.
- Consequences: Requires venv/pipx or container packaging; watch Python 3.14 wheel compatibility (`ASM-004`).

## DEC-006 — Preserve verbatim HERO Team Architecture alongside PR Sentinel technical architecture
- Date: 2026-12-27
- Status: Accepted
- Decision owner: HERO Orchestrator
- Context: Framework prompt asks not to replace/rewrite SCALE + HERO files while also requesting `ARCHITECTURE.md` for PR Sentinel technical architecture.
- Alternatives: Overwrite framework `ARCHITECTURE.md`; store PR Sentinel architecture under a different filename.
- Selected option: Store an untouched copy of the original file at `framework/SCALE-HERO-ARCHITECTURE.md` AND preserve its full text verbatim as Part 2 of `ARCHITECTURE.md`.
- Rationale: Zero framework lines lost while satisfying Workstream 3's exact filename requirement.
- Consequences: `ARCHITECTURE.md` serves both technical and orchestration readers clearly.

## DEC-007 — Structural repo intelligence via Tree-sitter + lightweight dependency graph (no vector DB in MVP)
- Date: 2026-12-27
- Status: Accepted
- Decision owner: Software Engineering / Repository Code Intelligence (simulated)
- Context: Large PRs need syntax-aware units and caller/callee grouping without running untrusted compilers or operating a vector DB (`RS-014`).
- Alternatives: Fixed-line chunking; LSP servers on untrusted repos; embedding/vector RAG DB from Day 1.
- Selected option: MIT-licensed `py-tree-sitter` (Py & TS/JS in P0) + bounded import/symbol adjacency graph + graceful `text_fallback` for unsupported languages.
- Rationale: Deterministic, fast, explainable, safe (no code execution), zero extra DB daemon.
- Consequences: Dynamic dispatch/reflection edges can be missed; fallback review still covers unsupported languages.

## DEC-008 — Mandatory File-Status Ledger & safe git-clone fallback past Git API limits
- Date: 2026-12-27
- Status: Accepted
- Decision owner: Large PR Analysis / HERO Orchestrator (simulated)
- Context: Existing tool skipped an 8,184-line PR; GitHub (`406`/300 files), GitLab (200 KB patch), and Bitbucket Cloud (8,000 lines / 200 files) truncate API diffs (`RS-009`–`RS-011`).
- Alternatives: Raise arbitrary line cap; silent patch compression (as in PR-Agent `git_patch.py`, `RS-002`).
- Selected option: Every changed file must hold explicit status `REVIEWED`, `EXCLUDED (reason)`, `FAILED (reason)`, or `PENDING`. Detect API truncation via `ProviderLimitError` and fall back to shallow/blobless `git` diff (`--no-ext-diff --no-textconv`, no hooks) when authorized.
- Rationale: Eliminates "false clean" silent skips while keeping token budgets realistic.
- Consequences: Slightly more state-machine logic and checkpoint storage; honest `partial: true` exit code `2` when incomplete.

## DEC-009 — Hybrid deterministic + AI security with strict provenance and Semgrep rules avoidance
- Date: 2026-12-27
- Status: Accepted
- Decision owner: Security Code Review / Quality & Security (simulated)
- Context: Semgrep CE engine is LGPL-2.1, but official `semgrep-rules` carry Semgrep Rules License v1.0 restricting third-party redistribution (`RS-012`). LLM-only security guesses mix certainty (`RS-017`).
- Alternatives: LLM-only security review; bundling Semgrep official rules; proprietary commercial scanners.
- Selected option: Orchestrate `Gitleaks` (MIT), `OSV-Scanner` (Apache-2.0), and `Opengrep` (LGPL-2.1, verifying rules license first per `ASM-005`) or user-supplied Semgrep rules in isolated subprocesses. Tag every finding `CONFIRMED_SCANNER`, `AI_HYPOTHESIS`, or `NEEDS_VERIFICATION`. Never allow AI output to drop scanner hits.
- Rationale: Legal safety, higher resilience to prompt injection, clear AppSec trust.
- Consequences: Optional `Trivy` (Apache-2.0) deferred to P1; missing binaries report `NOT_INSTALLED` instead of silent pass.

## DEC-010 — Replaceable `ModelProvider`: Mock + Ollama + OpenAI-compatible HTTP
- Date: 2026-12-27
- Status: Accepted
- Decision owner: Model Provider Integration (simulated)
- Context: Need local-first zero-cost inference, offline CI testing, and future provider flexibility without vendor SDK lock-in (`RS-015`).
- Alternatives: Direct OpenAI/Anthropic SDK coupling; LiteLLM heavy dependency wrapper.
- Selected option: Minimal `ModelProvider` protocol with `mock` (CI/tests), `ollama` (default local), and thin `httpx` `openai_compat` (opt-in for vLLM/llama.cpp/remote APIs), plus `is_external_egress` fail-closed `--offline` guard.
- Rationale: Tiny dependency footprint, covers both local and remote ecosystems cleanly.
- Consequences: Hardware limit on dev host (`15.7 GB` RAM, CPU-only Intel UHD — `RS-023`) means 3B–7B quantized models only for local dev smoke tests.

## DEC-011 — Untrusted-input containment & evidence validation (LLM01 defense-in-depth)
- Date: 2026-12-27
- Status: Accepted
- Decision owner: Quality & Security (simulated)
- Context: Source files, comments, and PR metadata can carry indirect prompt injections and secrets (`RS-017`).
- Alternatives: Relying solely on system prompt warnings or keyword blacklists.
- Selected option: Never execute repo code in main process; strict delimiter framing; zero LLM tool/write authority; deterministic evidence validator (quarantine fabricated path/line/snippet to `rejected_findings[]`); secret redaction & markdown image stripping; categorical uncalibrated confidence labels only.
- Rationale: Contains blast radius architecturally rather than betting on perfect LLM resistance.
- Consequences: Small risk of dropping a slightly misquoted valid finding (`ASM-007`), mitigated by normalized matching & dev-split measurement.

## DEC-012 — Storage & canonical exports (SQLite WAL → PostgreSQL; JSON + Markdown + SARIF 2.1.0)
- Date: 2026-12-27
- Status: Accepted
- Decision owner: Software Engineering (simulated)
- Context: P0 needs zero-daemon checkpoints; P1 needs multi-worker concurrency; GitHub & GitLab natively ingest SARIF 2.1.0 (`RS-018`).
- Alternatives: MongoDB + PostgreSQL dual-DB (like Kodus); JSON-only custom format.
- Selected option: SQLite WAL (P0) behind `CheckpointStore` protocol → PostgreSQL (P1; consider Postgres `SKIP LOCKED` queue before adding Redis). Export Markdown (completeness ledger first), canonical JSON, and OASIS SARIF 2.1.0 (plus GitLab Code Climate JSON adapter in P1).
- Rationale: Minimal ops burden (`/lindy`) and maximum standards interoperability.
- Consequences: Keep SQL portable between SQLite and PostgreSQL.

## DEC-013 — P1 frontend choice: prefer static Vite + React SPA over SSR Next.js unless SSR required
- Date: 2026-12-27
- Status: Proposed (P1 revisit)
- Decision owner: UI/UX & Software Engineering (simulated)
- Context: Next.js was listed as a candidate alongside React, Tailwind CSS, and shadcn/ui. Self-hosted single-container deployments stay simpler without a separate Node SSR server.
- Alternatives: Next.js full-stack SSR; HTMX server templates.
- Selected option: Prefer Vite + React + TypeScript + Tailwind CSS + shadcn/ui served as static assets by FastAPI (P1); switch to Next.js only if SSR/multi-tenant auth middleware becomes necessary.
- Rationale: Lower operational footprint for self-hosters (`Future you`).
- Consequences: Zero impact on P0 (no web UI in P0).

## DEC-014 — License recommendation: Apache-2.0 (NOT YET APPLIED — pending owner approval)
- Date: 2026-12-27
- Status: Proposed (awaiting explicit owner approval)
- Decision owner: Project Owner
- Context: Open-source distribution requires an OSI-approved license balancing enterprise adoption, patent protection, and contributor clarity (`RS-021`).
- Alternatives: MIT (no explicit patent grant); AGPL-3.0 (strong network copyleft, higher corporate friction — used by Kodus).
- Selected option: Recommend **Apache-2.0** (`LICENSE-RECOMMENDATION.md`); **do not commit `LICENSE` until approved.**
- Rationale: Explicit patent grant + retaliation clause + low adoption barrier for self-hosting teams.
- Consequences: Permissive license permits closed-source commercial hosting forks unless owner selects AGPL-3.0 instead.

## DEC-015 — Add `ai-code-review` category pack (10 domain skills) without duplicating core skills
- Date: 2026-12-27
- Status: Accepted
- Decision owner: HERO Orchestrator
- Context: PR Sentinel requires recurring code-review-specific engineering, integration, security, and evaluation playbooks.
- Alternatives: Bloating the 8 core skills with PR-Sentinel specifics.
- Selected option: Add `category-packs/ai-code-review/` with 10 focused `SKILL.md` files (common `name` + `description` frontmatter per `DEC-001`), keeping the 8 core skills untouched.
- Rationale: Clean separation of general delivery workflow vs domain expertise.
- Consequences: Pack manifest registered in `category-packs/README.md` and `manifest.json`.

---

## DEC-016 — Stage C entry under documented license exception
- Date: 2026-12-27
- Status: Accepted (explicit exception authorized by PROMPT 02)
- Decision owner: Project Owner / HERO Orchestrator
- Context: `SETUP-STAGE-GATE.md` returned `CONDITIONAL PASS` primarily because no `LICENSE` file has been approved yet (`DEC-014`). User issued PROMPT 02 directing immediate Stage C execution.
- Alternatives: Block all coding until license selected; stamp Apache-2.0 without approval.
- Selected option: Proceed with Stage C implementation **without** creating a `LICENSE` file; keep `LICENSE` blocked pending explicit owner selection (`Apache-2.0` recommended, `MIT`, or `AGPL-3.0`) before Stage L public release.
- Rationale: Unblocks engineering while strictly respecting the rule not to apply a license without approval.
- Consequences: `LICENSE` remains a mandatory Stage L launch condition.

## DEC-017 — Canonical security provenance labels aligned to PROMPT 02
- Date: 2026-12-27
- Status: Accepted (supersedes shorthand enum names in Stage S drafts)
- Decision owner: Security Code Review / Quality & Security
- Context: Stage S specs used shorthand labels (`CONFIRMED_SCANNER`, `AI_HYPOTHESIS`, `NEEDS_VERIFICATION`). PROMPT 02 specifies explicit self-documenting labels.
- Alternatives: Keep shorthand labels and alias them everywhere.
- Selected option: Use exact canonical provenance values across code, JSON Schema, SARIF properties, API, and UI:
  - `CONFIRMED_SCANNER_FINDING` (was `CONFIRMED_SCANNER`)
  - `AI_SUGGESTED_FINDING` (was `AI_HYPOTHESIS`)
  - `REQUIRES_MANUAL_VERIFICATION` (was `NEEDS_VERIFICATION`)
- Rationale: Eliminates ambiguity for human reviewers reading JSON/UI output.
- Consequences: All exporters, tests, and schemas use the canonical 3-value enum.

## DEC-018 — Include local FastAPI server, Vite/React SPA, and all three Git adapters in Stage C MVP build
- Date: 2026-12-27
- Status: Accepted (updates `DEC-004` / `DEC-013` schedule to satisfy PROMPT 02 Milestones 7 & 8)
- Decision owner: Project Owner / HERO Orchestrator
- Context: Stage S recommended deferring GitLab, Bitbucket, FastAPI, and UI to P1; PROMPT 02 explicitly requests Milestones 1–9 including GitHub/GitLab/Bitbucket adapters and the 10-view UI.
- Alternatives: Omit GitLab/Bitbucket/UI; build heavy multi-service Next.js + Postgres + Redis stack.
- Selected option: Build CLI-first core + SQLite WAL + FastAPI server + static Vite/React/TypeScript/Tailwind SPA (served directly by FastAPI, zero second Node server!) + all 3 Git provider adapters (`IMPLEMENTED` & `MOCK-TESTED` honestly; `LIVE-INTEGRATION-TESTED` only when live credentials exist). Keep PostgreSQL/Redis optional future deployment profiles documented via Docker Compose.
- Rationale: Satisfies PROMPT 02 end-to-end while keeping ₹0 local runtime simplicity and strict `core/` provider isolation.
- Consequences: Adapters without live credentials must report `MOCK-TESTED` (never claim live verified integration).
