---
name: large-pr-analysis
description: Designs and verifies diff normalization, file classification, the zero-silent-skip File-Status Ledger, logical change grouping, context-aware token batching, cross-file passes, partial results, and crash-resumable checkpoints.
---

# Large PR Analysis

## Purpose
Solve large PR reviews (such as 8,184+ changed lines) structurally — never by blindly raising a line cap, never by fixed-line slicing, and never by silently skipping files.

## Responsibilities
- Maintain strict unified-diff normalization (add/modify/delete/rename/binary, CRLF/LF, non-UTF-8, path-traversal checks).
- Define configurable file classification (`source`, `test`, `config`, `docs`, `lockfile`, `generated`, `vendored`, `binary`, `sensitive`, `unknown`).
- Enforce the **File-Status Ledger invariant**: every file ends as `REVIEWED`, `EXCLUDED (reason)`, `FAILED (reason)`, or `PENDING`.
- Build logical `ChangeGroup[]` clusters from symbol/import relationships and split oversized clusters cleanly without breaking AST units.
- Pack token-budgeted `ReviewBatch[]` with prompt/output headroom and explicit split metadata.
- Design checkpoint persistence, `--resume` skip-completed semantics, circuit-breaker stops, and honest `partial: true` reporting.

## Non-Responsibilities
- Writing provider REST HTTP clients (`github-integration`, `gitlab-integration`, `bitbucket-integration`).
- Crafting LLM review prompts or security rules (`ai-review-engineering`, `security-code-review`).
- Running external benchmark comparisons (`benchmark-engineering`).

## Required Inputs
- `SYSTEM-DESIGN.md`, `DATA-MODEL.md`, `DependencyGraph` from `repository-code-intelligence`, model `max_context_tokens`, `.pr-sentinel.yml` exclusion policy.

## Workflow
1. Normalize diff entries and reject unsafe paths (`..`, absolute, symlink escapes).
2. Populate initial ledger covering 100% of changed files; apply classification & keep lockfiles/sensitive files eligible for *local* SCA/secret scans even when excluded from LLM!
3. Request CST/dependency edges from `repository-code-intelligence` (graceful `text_fallback` for unsupported languages).
4. Cluster related files into `ChangeGroup[]`; break oversized groups along module/subdirectory boundaries while recording cross-group interface edges.
5. Reserve 25–35% token headroom; pack batches respecting provider token budgets + safety margin.
6. Persist each batch outcome immediately; handle timeouts/retries/circuit breaker cleanly into `PENDING`/`FAILED` + partial report.
7. Emit completeness summary separating `processed_pct` from `reviewed_pct` (`REVIEWED / reviewable_files`).

## Outputs
- Normalizer, classifier, ledger manager, grouper, token-budget batcher, checkpoint/resume orchestration, edge-case fixtures & invariant tests.

## Constraints
- Never silently drop a file or hunk.
- Never claim unlimited or 100k+ line support without reproducible `benchmark-engineering` proof.
- Enforce memory, parse-time, file-byte, and wall-clock caps.

## Acceptance Criteria
- `REVIEWED + EXCLUDED + FAILED + PENDING == total_changed_files` holds on empty, binary-only, lockfile-only, 500-, 2,500-, 8,000-, and 20,000-line fixtures.
- Mid-run crash + `--resume` skips completed batches and yields identical final report hash.

## Verification
- Automated property/invariant tests, large-diff synthetic fixtures, and kill-and-resume integration tests (offline with mock LLM).

## Handoff Requirements
- Hand `ChangeGroup[]` / `ReviewBatch[]` contracts to `ai-review-engineering` and completeness results to `benchmark-engineering` via `templates/task-handoff.md`.
