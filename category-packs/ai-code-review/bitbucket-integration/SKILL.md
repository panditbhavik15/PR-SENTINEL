---
name: bitbucket-integration
description: Designs and implements the Bitbucket Cloud and Data Center pull request adapter, handling Bitbucket's strict 200-file and 8,000-line Cloud diff caps via git-clone fallback and idempotent PR comments.
---

# Bitbucket Integration

## Purpose
Implement `GitProviderAdapter` for Bitbucket Cloud and Bitbucket Data Center (P1) so large PRs exceeding Bitbucket Cloud's 8,000-line / 200-file / 100 KB-per-file limits are still accounted for completely.

## Responsibilities
- Fetch PR metadata, commit SHAs, diffstat pagination, and individual diffs.
- Detect Bitbucket Cloud truncation limits (200 files, 2,000 lines/100 KB per file, 8,000 lines total PR) and fall back to safe git-clone diffing.
- Handle Bitbucket Cloud vs Data Center auth and pagination differences cleanly inside the adapter.
- Verify `X-Hub-Signature` webhook HMAC (constant-time) and deduplicate deliveries.
- Publish idempotent summary/inline comments (`dry_run=True` default).

## Non-Responsibilities
- Core engine logic, AST parsing, model calls, or security scanner execution.
- Operating Bitbucket Data Center infrastructure.

## Required Inputs
- `API-SPECIFICATION.md`, `RESEARCH_LOG.md` (`RS-011`), `SECURITY-REQUIREMENTS.md`, mocked Cloud & DC fixtures.

## Workflow
1. Separate Cloud (`api.bitbucket.org/2.0`) and Data Center URL/auth strategies cleanly.
2. Paginate `diffstat` completely; detect oversized files/PRs and raise `ProviderLimitError`.
3. Use safe `git` fallback (`--no-ext-diff --no-textconv`) to compute full canonical diff.
4. Map comment anchoring to Bitbucket inline line API with fallback to summary comment when anchor invalid.
5. Pass shared `GitProviderAdapter` contract test suite.

## Outputs
- `BitbucketAdapter` (Cloud + DC), webhook verifier, Bitbucket Pipelines template, contract tests, and limit notes.

## Constraints
- Never silently drop files past 200 files or 8,000 lines.
- Deferred to P1 unless reprioritized in `DECISIONS.md`.

## Acceptance Criteria
- Fixture PR with 8,184+ lines / 250 files triggers clone fallback cleanly and accounts for 100% of files.
- Identical contract test pass rate as GitHub/GitLab adapters.

## Verification
- Offline `pytest` contract tests for Cloud & DC pagination, limit detection, HMAC verification, and anchor fallback.

## Handoff Requirements
- Report via `templates/task-handoff.md` to `quality-security` and `hero-orchestrator`.
