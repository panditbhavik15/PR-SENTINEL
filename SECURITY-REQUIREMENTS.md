# Security Requirements — PR Sentinel

> **Owner:** `quality-security` (simulated sequentially by HERO)
> **Stage:** `S — SETUP` | **Task:** `PR-007`, `PR-015` | **Last updated:** `2026-12-27`
>
> Aligned with OWASP ASVS 5.0.0 (proportionate subset), NIST SSDF SP 800-218, OWASP Top 10, and OWASP LLM Top 10 (`LLM01:2025`). Verification of each requirement occurs in Stage C/A with recorded test evidence — **all statuses are `PLANNED` in Stage S.**

| ID | Control | Requirement | ASVS / SSDF / OWASP Ref | Target Verification | Stage |
|---|---|---|---|---|---|
| SEC-001 | Least privilege | Default GitHub/GitLab/Bitbucket permissions: read-only metadata/content; comment-write ONLY with explicit `--publish`; never request merge/push/admin scopes | ASVS V4 / SSDF PO.3 | Adapter permission docs + token scope test | P0 |
| SEC-002 | Webhook auth | Constant-time HMAC/token validation on all webhook endpoints; reject missing/invalid signatures with `401`; deduplicate delivery IDs | ASVS V2/V13 | Invalid/missing/replayed webhook tests | P1 |
| SEC-003 | Secret protection | Zero secrets in code, prompts, logs, error messages, or PR comments. Secret-redaction masker runs before logging, storing, and publishing. Sensitive files (`.env*`, `*.pem`, `*.key`) excluded from LLM context. | ASVS V6/V7 / SSDF PS.1 | Dummy-secret fixture leakage test + Gitleaks self-scan | P0 |
| SEC-004 | Offline privacy | `--offline` mode fails closed if configured `ModelProvider.is_external_egress` is `True`; zero outbound network calls permitted in offline runs | Privacy-by-design | Socket-blocked CI/unit test | P0 |
| SEC-005 | Untrusted input & no code execution | Treat all repo files, comments, PR metadata, and scanner inputs as untrusted. Never execute repo code, hooks, `textconv`, or `ext-diff` in main process. | SSDF PW.8 / T-03 | Subprocess flag audit + malicious git-hook fixture | P0 |
| SEC-006 | Safe subprocess invocation | All `git` and scanner invocations use argv arrays (`shell=False`), `--` separators, validated refs, and explicit timeouts | ASVS V5 / CWE-78 | Metacharacter filename/branch test suite | P0 |
| SEC-007 | Path containment | Reject `..`, absolute paths, NUL bytes, and symlink escapes outside temporary workspace | ASVS V12 / CWE-22 | Traversal + symlink diff tests | P0 |
| SEC-008 | Prompt-injection defense | Separate system instructions from untrusted code via strict delimiters; grant LLM zero write/shell/network tools; cross-check findings deterministically; sanitize external markdown images/links in output | OWASP LLM01:2025 | Prompt-injection fixture suite | P0 |
| SEC-009 | Security finding provenance | Every security finding carries `CONFIRMED_SCANNER`, `AI_HYPOTHESIS`, or `NEEDS_VERIFICATION`. AI output may never overwrite or drop deterministic scanner findings. | Trust/integrity | Schema + fusion unit tests | P0 |
| SEC-010 | Scanner sandboxing | Server workers run deterministic scanners in `--network=none`, non-root, read-only rootfs, `cap_drop: [ALL]`, CPU/RAM/PID-capped containers | ASVS V14 | Container config review + security smoke test | P1 |
| SEC-011 | Dependency & supply chain | Pin dependencies, pin GitHub Actions to commit SHAs, generate SBOM, run OSV-Scanner / pip-audit in CI; audit bundled rule licenses (no Semgrep Rules License v1.0 bundling!) | NIST SSDF PW.4 / PS.3 | CI workflow + license check | P0/A |
| SEC-012 | Rate limiting & resource caps | Bounded retries, per-file byte/time limits, batch caps, circuit breaker; server endpoints apply IP/repo rate limiting | ASVS V11 / V13 | Oversized-file + `429` retry tests | P0/P1 |
| SEC-013 | Data retention & deletion | Temporary clones deleted in `finally`; no full repo mirror persisted post-run; CLI `db purge` & P1 `DELETE /api/v1/runs/{id}` + configurable TTL | Privacy minimization | Cleanup & purge verification tests | P0/P1 |
| SEC-014 | Audit logging | Structured JSON logs recording `run_id`, actor/trigger, repo, SHA, tool versions, exclusions, scanner status, publish actions — zero secrets/raw full source | ASVS V7 | Log inspection test | P0 |
| SEC-015 | SSRF protection | Validate configured self-hosted hostnames/URLs against allowlist; block cloud metadata/link-local IPs by default; restrict redirects | ASVS V12 / CWE-918 | SSRF unit tests | P1 |
| SEC-016 | Security error handling | Generic external error messages with correlation ID; no stack traces or internal filesystem paths in HTTP responses | ASVS V7 | API error contract tests | P1 |
| SEC-017 | Fork PR CI safety | Document/enforce `pull_request` (never `pull_request_target` on untrusted code) with read-only permissions for forks | GitHub security guidance | Workflow template review | P0/A |
| SEC-018 | Honest security claims | Every report/README states deterministic rules + AI do not guarantee complete vulnerability detection | Evidence rule | Doc review gate | P0 |

## Distinction of Security Finding Classes (Mandatory Product Rule)
1. **`CONFIRMED_SCANNER`** — Matched deterministically by a pinned scanner rule (e.g., Gitleaks, OSV-Scanner, Opengrep/user-supplied Semgrep rule). Still note scanners can have false positives (e.g., test fixture keys).
2. **`AI_HYPOTHESIS`** — Identified solely by LLM reasoning over code/context; **must** pass evidence validation (real file/line/snippet), requires human review.
3. **`NEEDS_VERIFICATION`** — Ambiguous taint/authz/race path, scanner-AI disagreement, or incomplete cross-file context requiring explicit manual verification.
