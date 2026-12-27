---
name: github-integration
description: Designs and implements the GitHub PR adapter, paginated file fetching, API-limit clone fallback, idempotent comment publishing, SARIF upload integration, and safe GitHub Actions templates for PR Sentinel.
---

# GitHub Integration

## Purpose
Implement `GitProviderAdapter` for GitHub Cloud and GitHub Enterprise Server (GHES) with minimal permissions, complete file enumeration, and safe fork-PR handling.

## Responsibilities
- Fetch PR metadata, base/head SHAs, and paginated `/pulls/{n}/files` lists (up to GitHub's 3,000-file REST ceiling).
- Detect HTTP `406` / oversized unified-diff limits (>300 files or size caps) and raise `ProviderLimitError` to trigger shallow/blobless git-clone fallback.
- Verify webhook `X-Hub-Signature-256` HMAC (constant-time) and deduplicate `X-GitHub-Delivery` (P1 server mode).
- Publish idempotent summary and capped inline comments using hidden HTML markers (`dry_run=True` by default).
- Integrate OASIS SARIF 2.1.0 compatibility for GitHub Code Scanning.
- Document/maintain safe `pull_request` (never `pull_request_target` on untrusted fork code) workflow permissions.

## Non-Responsibilities
- Core diff classification, AST parsing, LLM prompting, or finding ranking (owned by core/specialist skills).
- General CI/CD rollout or secret store ops (owned by `automation-devops`).
- Approving, merging, or pushing commits to pull requests.

## Required Inputs
- `API-SPECIFICATION.md` (`GitProviderAdapter` protocol), `SECURITY-REQUIREMENTS.md` (`SEC-001`, `SEC-002`, `SEC-017`), target repo/PR metadata, scoped token or mock HTTP fixtures.

## Workflow
1. Validate config, host allowlist (for GHES), and minimal read scopes.
2. Fetch PR metadata + paginate all changed files; detect truncation or `406`.
3. Invoke safe clone fallback (`--no-ext-diff --no-textconv`, no hooks) when limits hit and enabled.
4. Normalize responses into `NormalizedDiff` without leaking GitHub SDK types outside the adapter.
5. Format outbound Markdown/inline comments after secret redaction and image-link stripping.
6. Support `--dry-run` preview and idempotent comment updates on `--publish`.
7. Execute shared Git-provider contract tests against `httpx.MockTransport` fixtures.

## Outputs
- `GitHubAdapter` module, webhook verifier (P1), reusable GitHub Actions template, contract-test fixtures, and documented scope/limit notes.

## Constraints
- Thin typed `httpx` client (no heavy SDK leak into `core/`).
- Least privilege: `contents: read`, `pull-requests: read` (+ `write` only when `--publish`).
- Zero live GitHub mutations during tests unless explicitly authorized.

## Acceptance Criteria
- Contract suite passes for <300 files, >300 files (`406` → clone fallback), binary/rename/delete files, `429` rate-limit backoff, and idempotent comment re-runs.
- Fork-PR workflow uses `pull_request` without exposing secrets.

## Verification
- Offline `pytest` contract tests covering pagination, `406`, `429`, retries, redaction, and HMAC forgery rejection (P1).
- Manual/recorded dry-run on one real public PR before Stage C exit.

## Handoff Requirements
- Use `templates/task-handoff.md`; hand results to `quality-security` (permission/SSRF/HMAC check) and `hero-orchestrator`.
