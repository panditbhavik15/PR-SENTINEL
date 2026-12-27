# Security Policy — PR Sentinel

> **Stage:** `S — SETUP` — PR Sentinel is currently in design/setup (no executable release exists yet). Configure private vulnerability reporting (e.g., GitHub Security Advisories) before accepting external users in Stage L.

## Reporting a Vulnerability
**Please do not open a public GitHub issue for security vulnerabilities.**

Once GitHub Private Vulnerability Reporting is enabled on `panditbhavik15/PR-SENTINEL`, submit reports there (or contact the repository owner privately). Include:
- Affected component/version/commit SHA.
- Description and potential impact (e.g., prompt injection bypass, command injection, secret leak, path traversal, webhook auth bypass).
- Minimal reproducible proof-of-concept using **synthetic/fake data only** (no real credentials or third-party targets).

## Scope & Honest Limitations
- PR Sentinel treats reviewed repository content as untrusted input and aims for defense-in-depth (`THREAT-MODEL.md`, `SECURITY-REQUIREMENTS.md`).
- **Complete vulnerability detection is never guaranteed** — neither deterministic scanners nor AI review catch every flaw.
- No formal security audit or certification has been performed.
