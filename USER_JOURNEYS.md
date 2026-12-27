# User Journeys — PR Sentinel

> **Owner:** `ui-ux-specialist` & `product-discovery` (simulated sequentially by HERO)
> **Stage:** `S — SETUP` | **Task:** `PR-008` | **Last updated:** `2026-12-27`

## Journey 1 — Individual Developer Reviewing a Local Large Change (P0)
- **Trigger:** Developer finishes a 3,200-line refactor before pushing and wants real bug checks without uploading code to a third-party cloud.
- **Steps:**
  1. Runs `pr-sentinel review --base main --head HEAD --provider ollama --model <local-model>`.
  2. Sees upfront preflight: detected languages, file count, estimated exclusions (e.g., `package-lock.json`), local hardware notice, and confirmation that zero external egress occurs.
  3. Watches batch progress (or resumes with `--resume` after Ctrl+C / timeout).
  4. Reads terminal/Markdown output: **Completeness Ledger** first (e.g., 42 `REVIEWED`, 6 `EXCLUDED` with reasons, 0 `FAILED`, 0 `PENDING`), then ranked findings separated into `CONFIRMED_SCANNER`, `AI_HYPOTHESIS`, and `NEEDS_VERIFICATION`.
- **Empty/Error states:** Missing Ollama binary → clear actionable install hint + option to run deterministic security-only mode (`--scanners-only`). Unparseable file → marked `FAILED (parse_timeout)` without aborting remaining files.

## Journey 2 — Open-Source Maintainer Facing an 8,184-Line PR (P0)
- **Trigger:** Contributor opens an 8,184-line PR that an existing bot skipped due to a 2,500-line limit.
- **Steps:**
  1. GitHub Action triggers `pr-sentinel review --pr 436 --dry-run` (or maintainer runs locally with read-only token).
  2. GitHub unified diff returns `406` (or exceeds file cap) → PR Sentinel automatically falls back to shallow git fetch (if enabled) and enumerates all changed files.
  3. Generated/lockfile/build outputs are marked `EXCLUDED` with explicit rule names (e.g., `EXCLUDED: lockfile pattern package-lock.json`).
  4. Core Python/TS files are parsed with Tree-sitter, grouped by import/dependency relationship, batched, reviewed individually, checked cross-file, deduplicated, evidence-validated, and ranked.
  5. Outputs canonical JSON, SARIF 2.1.0, and Markdown PR summary with full completeness table (`REVIEWED` / `EXCLUDED` / `FAILED` / `PENDING`) — zero silent skips.
- **Failure state:** Token lacks permission or wall-clock limit hits at batch 14/20 → publishes **partial report** showing batches 1–14 `REVIEWED`, 15–20 `PENDING`, and exact `--resume` command.

## Journey 3 — Security / AppSec Engineer Triaging a PR (P0/P1)
- **Trigger:** Security engineer audits high-risk auth/payment PRs across GitHub and GitLab repos.
- **Steps:**
  1. Runs PR Sentinel with deterministic scanners enabled (Opengrep/Semgrep CE engine, Gitleaks, OSV-Scanner) plus AI contextual triage.
  2. Inspects SARIF 2.1.0 inside GitHub Code Scanning / GitLab Security tab (or P1 Web UI).
  3. Filters immediately by `CONFIRMED_SCANNER` (hardcoded token, vulnerable dependency, SQLi AST match) vs `AI_HYPOTHESIS` (authz logic flaw) vs `NEEDS_VERIFICATION` (ambiguous taint path).
  4. Confirms secrets are masked/redacted in PR comments and logs while retaining exact file/line location.
- **Trust guardrail:** UI/report explicitly states deterministic rules + AI cannot guarantee 100% vulnerability detection.

## Journey 4 — Engineering Team Self-Hosting Multi-Platform Mode (P1)
- **Trigger:** 30-person team using GitHub + GitLab + Bitbucket deploys PR Sentinel inside private VPC with Docker Compose.
- **Steps:**
  1. Operator configures `.env` with scoped webhook secrets, read-minimal tokens, PostgreSQL, Redis, and internal Ollama/vLLM endpoint.
  2. Webhook hits FastAPI receiver → signature verified → job enqueued → worker executes isolated review → posts idempotent comments + updates dashboard.
  3. Team tracks completeness, false-positive marks (`valid` / `false_positive` / `wont_fix`), and processing latency in the P1 web dashboard (designed for WCAG 2.2 AA).

## Journey 5 — Benchmark Contributor Reproducing Quality Claims (P0/P1)
- **Trigger:** Contributor evaluates a new prompt, chunking strategy, or local model.
- **Steps:**
  1. Runs `pr-sentinel bench --dataset <manifest> --provider <model>`.
  2. Gets standardized JSON + Markdown report covering precision, recall, F1, FP rate, duplicate rate, localization accuracy, evidence validity, throughput, RAM/VRAM, and completeness — never cherry-picked numbers.
