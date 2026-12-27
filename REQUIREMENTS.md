# Requirements Specification — PR Sentinel

> **Owner:** `product-discovery` (simulated sequentially by HERO)
> **Stage:** `S — SETUP` | **Task:** `PR-008` / `PR-009` | **Last updated:** `2026-12-27`

## 1. Functional Requirements

| ID | Priority | Requirement | Acceptance Criterion (Testable) |
|---|---|---|---|
| FR-001 | P0 | **Local & Provider Diff Ingestion** — Ingest changes from a local git range/patch or GitHub PR (GitLab/Bitbucket in P1) into a canonical `NormalizedDiff`. | Identical internal representation produced for local git diff and mocked GitHub PR payload containing add/modify/delete/rename/binary files. |
| FR-002 | P0 | **API Limit Fallback** — Detect Git provider truncation/406/file-cap errors and fall back to shallow/filtered git fetch of base & head commits when authorized. | Simulated HTTP `406` on >300 files triggers fallback path and still enumerates 100% of changed files (or marks explicit `FAILED` with reason if clone disabled/unavailable). |
| FR-003 | P0 | **File Classification** — Classify every changed file (`source`, `test`, `config`, `docs`, `lockfile`, `generated`, `vendored`, `binary`, `unknown`) with rule provenance. | Fixtures for `package-lock.json`, `*.pb.go`, minified `.js`, binary PNG, `migrations/`, and normal `.py`/`.ts` files receive expected labels and policy actions. |
| FR-004 | P0 | **Explicit File-Status Ledger** — Track every changed file as `REVIEWED`, `EXCLUDED` (with reason), `FAILED` (with reason), or `PENDING`. | Unit invariant asserts `len(ledger) == len(all_changed_files)` and no file disappears silently under timeout, exclusion, parse error, or model error. |
| FR-005 | P0 | **Syntax-Aware Parsing** — Parse Python and TypeScript/JavaScript using Tree-sitter; extract enclosing functions/classes/imports/changed symbols. | Modified hunk inside a 200-line function captures the full enclosing AST node; syntax-error files still produce partial CST or fall back cleanly without crashing. |
| FR-006 | P0 | **Logical Grouping & Context Batching** — Group related changed symbols/files using import/call edges and directory proximity; pack batches within explicit token budgets. | Related caller/callee files appear in the same batch when within budget; oversized single functions split explicitly at AST boundaries with overlap metadata. |
| FR-007 | P0 | **Individual & Cross-File Review** — Run per-batch bug/quality review followed by cross-file interface/contract analysis across exported/modified symbols. | Seeded cross-file signature mismatch fixture triggers a cross-file finding referencing both files. |
| FR-008 | P0 | **Structured Finding Schema** — Every finding stores `file_path`, `line_start`, `line_end`, `title`, `explanation`, `evidence_snippet`, `why_problematic`, `severity`, `confidence_label`, `confidence_basis`, `category`, `suggested_fix`, `provenance`, `source_tool`, `rule_id`. | JSON Schema validation rejects findings missing required fields or emitting numeric calibrated probability without a calibration record. |
| FR-009 | P0 | **Evidence Validation** — Deterministically verify each AI finding's path, line range, and quoted snippet against the actual head/base file or diff hunks. | Findings citing nonexistent files, out-of-range lines, or fabricated code snippets are dropped or moved to `unverified_rejected` audit log (never published as verified findings). |
| FR-010 | P0 | **Deduplication & Ranking** — Collapse duplicate findings emitted across overlapping batches or by both scanner and AI; rank by severity, provenance, and category. | Duplicate seeded findings within ±3 lines with matching rule/root-cause signature merge into one finding preserving all provenance sources. |
| FR-011 | P0 | **Hybrid Security Review** — Execute deterministic scanners (Gitleaks, OSV-Scanner, Opengrep/Semgrep CE engine) and fuse with AI security review, preserving distinct provenance labels: `CONFIRMED_SCANNER`, `AI_HYPOTHESIS`, `NEEDS_VERIFICATION`. | Scanner output never gets downgraded to hidden or overwritten by AI prompt injection; output explicitly labels all 3 provenance classes. |
| FR-012 | P0 | **Model Provider Abstraction** — Plug in Ollama, OpenAI-compatible HTTP endpoint, or deterministic mock provider via a common protocol without altering the review engine. | Swapping mock ↔ Ollama ↔ OpenAI-compatible requires config change only; zero imports of provider SDKs inside `core/`. |
| FR-013 | P0 | **Resumable Checkpoints & Partial Results** — Persist per-batch and per-file state in SQLite; resume after crash/timeout and emit partial reports with accurate `PENDING`/`FAILED` counts. | Killing a run mid-batch and re-running with `--resume` completes remaining batches without re-reviewing `REVIEWED` batches. |
| FR-014 | P0 | **Canonical Exports** — Output Markdown (human summary + ledger), JSON (canonical schema), and OASIS SARIF 2.1.0 (security findings). | SARIF output validates cleanly against official SARIF 2.1.0 schema; Markdown summary always includes completeness ledger table/counts. |
| FR-015 | P0 | **GitHub Publisher (Dry-Run Default)** — Support `--dry-run` (default) and explicit `--publish` to post summary + inline comments respecting GitHub API limits and idempotent comment markers. | Re-running `--publish` updates/dedups instead of duplicating identical review comments; secret values are redacted prior to publishing. |
| FR-016 | P1 | **GitLab & Bitbucket Adapters** — Implement MR/PR ingestion, git-clone fallback, comment publishing, and GitLab SARIF / Code Climate export. | Contract test suite passes identically against GitHub, GitLab, and Bitbucket fixture harnesses. |
| FR-017 | P1 | **Webhook Server & Job Queue** — FastAPI server validating webhook HMAC/tokens, enqueuing async jobs (Redis + worker), persisting state in PostgreSQL. | Invalid signatures return `401/403`; duplicate webhook deliveries are idempotent; rate limits enforced. |
| FR-018 | P1 | **Web Review Dashboard** — Responsive UI showing completeness ledger, filterable findings by severity/provenance/file, diff evidence, and feedback triage (`valid`/`false_positive`/`wont_fix`). | Passes keyboard navigation, contrast, and WCAG 2.2 AA review checklist before Launch. |
| FR-019 | P2 | **Feedback Calibration & Policy Engine** — Custom org rules, feedback-assisted precision tracking, calibrated confidence scoring *only* after labelled dataset validation. | Calibration curve & Brier score documented before exposing numeric probability. |

## 2. Non-Functional Requirements

| ID | Category | Requirement | Target / Constraint |
|---|---|---|---|
| NFR-001 | **Reliability** | Deterministic offline core tests; bounded retries with exponential backoff + jitter on transient HTTP/LLM errors; no infinite retry loops. | Max 3 retries per batch; circuit breaker after consecutive provider failures. |
| NFR-002 | **Performance & Resources** | Configurable memory, CPU, concurrency, file-size, wall-clock timeout, and token-budget ceilings. Fail gracefully to partial report when exceeded. | Default hard limits documented in `SYSTEM-DESIGN.md`; no silent OOM kills. |
| NFR-003 | **Privacy & Local-First** | Zero outbound network calls in local/offline mode (`ollama` + local git + offline rule/DB flags). | Verified by automated egress-blocked test in Stage C/A. |
| NFR-004 | **Portability** | Core engine has zero Git-provider SDK imports and zero mandatory cloud vendor dependencies. Runs on Linux, macOS, Windows (Python 3.11+). | Tested on Linux CI + Windows dev host (`Python 3.14.3` present — verify `tree-sitter` & wheel support on 3.11–3.14!). |
| NFR-005 | **Observability** | Structured JSON logs with run ID, batch ID, timing, token counts, retries, and redaction of secrets/tokens. No raw secret logging. | Automated test asserts injected dummy tokens never appear in logs or outputs. |
| NFR-006 | **Maintainability** | Typed Python codebase, schema-validated JSON contracts, ADR traceability, clear plugin interfaces. | `ruff`, `mypy`, `pytest` enforced in Stage A CI. |
| NFR-007 | **Accessibility (P1 UI)** | Web UI meets W3C WCAG 2.2 AA as baseline target (keyboard, focus, contrast, ARIA, non-color-only severity badges). | Requires formal automated + manual audit before Launch claim. |
| NFR-008 | **Cost** | Stage S–C dev & CI require ₹0 extra infrastructure spend; optional paid APIs disabled by default. | Enforced by explicit opt-in flag & budget cap guardrails. |

## 3. Security Requirements Cross-Reference
Detailed security controls (`SEC-001`–`SEC-018`) live in `SECURITY-REQUIREMENTS.md` and `THREAT-MODEL.md` — including least-privilege permissions, HMAC webhook validation, prompt-injection containment, untrusted-repo isolation (no code execution in main process), secret redaction, SSRF protection on self-hosted URLs, and data retention/deletion.

## 4. Edge Cases Required in Testing
- Empty PR (0 changed files).
- Binary-only PR / lockfile-only PR / generated-code-only PR (all `EXCLUDED` with explicit reason; completeness = 100%).
- Rename-only and permission-only file changes.
- PR exceeding GitHub 300-file unified diff limit / Bitbucket 8,000-line Cloud limit.
- Single file containing 5,000+ changed lines or syntax errors.
- Unicode, CRLF/LF mixed line endings, non-UTF-8 files.
- Malicious symlinks / path traversal (`../`) in diff paths or git archive extraction.
- Prompt injection strings in code comments, PR titles, PR bodies, and commit messages.
- Provider timeout / rate limit (`429`) mid-run with `--resume`.
- Secret appearing inside a diff snippet quoted by a finding (must be redacted before output/commenting!).
