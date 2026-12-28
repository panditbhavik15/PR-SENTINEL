# Security Policy — PR Sentinel

> **Status:** Local MVP with an implemented, test-covered security baseline. No formal external security audit or certification has been performed. See `THREAT-MODEL.md` and `SECURITY-REQUIREMENTS.md`.

## Reporting a Vulnerability
**Please do not open a public GitHub issue for security vulnerabilities.**

Once GitHub Private Vulnerability Reporting is enabled on `panditbhavik15/PR-SENTINEL`, submit reports there (or contact the repository owner privately). Include:
- Affected component/version/commit SHA.
- Description and potential impact (e.g., prompt injection bypass, command injection, secret leak, path traversal, webhook auth bypass, SSRF).
- Minimal reproducible proof-of-concept using **synthetic/fake data only** (no real credentials or third-party targets).

## Implemented Security Controls

- **Untrusted PR content:** Titles, descriptions, refs, paths, diffs, and model output are treated as data. Untrusted payloads are wrapped in escaped `<untrusted_code>` delimiters, secrets are redacted, and injection signals are logged as telemetry. Deterministic scanner findings cannot be suppressed by prompt injection.
- **Git and scanner subprocesses:** Argv-list invocation with `shell=False`, explicit timeouts, git hooks/ext-diff/textconv disabled, and validated git refs. Scanner output paths are normalized and restricted to the workspace/target files.
- **Path containment:** Diff paths reject NUL/control characters, absolute paths, drive paths, and `..` traversal. Local workspace reads resolve real paths and reject symlink escapes. Patch files are size-limited.
- **Outbound URL guard:** Git API and model endpoint URLs must use `http`/`https` and cannot target link-local, multicast, unspecified, or cloud metadata addresses. Bitbucket pagination only follows same-origin URLs on configured allowed hosts. HTTP redirects are disabled.
- **Server authentication:** Protected API routes use bearer-token authentication when `PR_SENTINEL_SERVER_API_TOKEN` is set. Without a token, only loopback clients are accepted; requests from non-loopback clients are refused. Webhooks always require valid secrets/signatures and are rejected when secrets are unset.
- **Webhook hardening:** Constant-time HMAC/token checks, delivery replay deduplication, 1 MB body limit, and JSON object validation with safe error responses.
- **Secrets:** Logs, structured fields, warnings, findings, Markdown, and API errors redact common credential formats and recursively redact nested log metadata. No real secrets are committed; `.env` is gitignored.
- **External response validation:** Git provider and scanner JSON responses are type-checked; malformed JSON or structures fail explicitly or mark the scanner `DEGRADED` with a warning. One failing scanner adapter cannot crash a review.
- **Storage integrity:** SQLite access is serialized with a lock, final results are saved transactionally, and run deletion removes related feedback rows. Review re-runs are allowed under separate run IDs.
- **Report safety:** Markdown export sanitizes outbound text, escapes table cells, and chooses a code fence longer than any backtick run in evidence. SARIF paths are URI-encoded.

## Scope & Honest Limitations
- PR Sentinel treats reviewed repository content as untrusted input and aims for defense-in-depth (`THREAT-MODEL.md`, `SECURITY-REQUIREMENTS.md`).
- **Complete vulnerability detection is never guaranteed** — neither deterministic scanners nor AI review catch every flaw.
- Webhook routes validate and deduplicate deliveries but do not enqueue reviews yet. There is no autofix feature, background queue, or job cancellation.
- DNS resolution is not re-checked after URL allowlist validation; host allowlists and blocked metadata ranges are enforced on the URL host itself.
- Rate limits, token rotation, multi-user RBAC, and audit-log export are not implemented in this local MVP.
- No formal security audit or certification has been performed.

## Phase 2 Review Intelligence Security Controls

- **Agents treat all PR content as untrusted:** each specialized agent uses the isolated `<untrusted_code>` payload with redacted secrets and escaped delimiters. Repository memory conventions are also inserted as untrusted data. Agent names and roles come from local config, never from model output.
- **Strict output validation:** model findings and fixes are validated against JSON Schema, path sanitizers, line/evidence checks, and bounded sizes. AI output can never mark a finding `CONFIRMED`; only deterministic scanners can. Duplicate/conflicting agent opinions are resolved by the consensus engine with visible notes.
- **Safe fixes:** fix prompts redact secrets and neutralize delimiters. The model cannot choose arbitrary paths or commands. Related tests run only as an argv list (`sys.executable -m pytest`) inside a bounded temporary workspace copy with symlinks skipped and credential-like environment variables removed. Original files change only after explicit human approval, allowed status validation, and baseline SHA-256 verification. The system never pushes or merges.
- **Repository memory:** records are scoped by SQL `provider:repo_ref`, redacted recursively before storage, limited in size, expired by TTL, and deletable by record or repository. Full PR content and credentials are not stored.
- **Orchestration:** bounded thread pool, per-agent timeouts, retry limits, circuit breaker, cooperative cancellation, and one error envelope with redacted details. Background jobs are API-authenticated and in-process only.
- **Audit trail:** findings, agent executions, timelines, investigations, regression checks, fix proposals/approvals, and memory records remain attached to the run or repository store for review.

### Remaining Phase 2 Limitations
- Fix test validation covers discovered related Python tests only; other languages are marked `SKIPPED`.
- Job state and cancellation tokens are in-memory; a server restart loses job progress (stored runs remain).
- Model cost is an estimate from configured per-1K token rates and estimated token counts.
- Fix proposals can include replacement source content in the local SQLite store while pending approval; retention/purge controls apply, and API responses omit that field.
