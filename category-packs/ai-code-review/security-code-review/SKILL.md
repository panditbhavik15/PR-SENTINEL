---
name: security-code-review
description: Orchestrates hybrid deterministic security scanning (Gitleaks, OSV-Scanner, Opengrep/Semgrep CE engine, optional Trivy) with AI triage, strict provenance tagging, secret redaction, license-clean rule management, and OASIS SARIF 2.1.0 output.
---

# Security Code Review

## Purpose
Deliver trustworthy, auditable security analysis combining deterministic open-source scanners and AI-assisted contextual review — explicitly separating confirmed scanner matches from AI hypotheses and manual-verification items.

## Responsibilities
- Wrap OSS deterministic scanners via safe subprocess adapters (`shell=False`, `--`, timeouts, read-only mounts / sandbox container in server mode):
  - **Gitleaks** (MIT) for secrets (including files excluded from LLM context!).
  - **OSV-Scanner** (Apache-2.0) for dependency vulnerabilities (including lockfiles excluded from LLM!).
  - **Opengrep** (LGPL-2.1) or **Semgrep CE engine** with license-clean/user-supplied rules (never bundle Semgrep Rules License v1.0!).
  - Optional **Trivy** (Apache-2.0) for IaC/containers/SBOM (P1).
- Normalize scanner outputs into canonical `Finding` objects with exact `provenance`:
  1. `CONFIRMED_SCANNER`
  2. `AI_HYPOTHESIS`
  3. `NEEDS_VERIFICATION`
- Enforce secret redaction on all quoted snippets, logs, and comments (mask matched token values!).
- Map security review categories to OWASP Top 10, OWASP ASVS 5.0.0, OWASP LLM Top 10 (`LLM01:2025`), and NIST SSDF SP 800-218 references.
- Export valid OASIS **SARIF 2.1.0** for GitHub Code Scanning and GitLab Security ingestion.

## Non-Responsibilities
- Overarching product threat modeling or legal/compliance sign-off (owned by core `quality-security`).
- Git provider comment publishing (`github-integration`, etc.).

## Required Inputs
- Sandboxed workspace, `FileStatusLedger`, `SECURITY-REQUIREMENTS.md`, scanner binary paths/versions, verified ruleset path.

## Workflow
1. Detect installed scanners (`detect()`); record `NOT_INSTALLED` honestly (never report "0 vulns" if a scanner didn't run!).
2. Execute Gitleaks (including sensitive files), OSV-Scanner (including lockfiles), and Opengrep/rules safely with timeouts.
3. Parse raw JSON/SARIF outputs into `CONFIRMED_SCANNER` findings (preserve rule ID & CWE where present).
4. Optionally feed scanner finding summaries to `ai-review-engineering` for contextual triage/enrichment — never permitting AI to delete/suppress scanner hits.
5. Tag AI-only security suggestions `AI_HYPOTHESIS` and ambiguous/partial-context items `NEEDS_VERIFICATION`.
6. Redact all secrets and sanitize outbound markdown.
7. Emit schema-validated SARIF 2.1.0 report plus honest coverage disclaimer.

## Outputs
- Scanner adapter modules, SARIF 2.1.0 exporter, provenance-fusion tests, redaction utilities, ruleset license audit record.

## Constraints
- **Never bundle `semgrep-rules` (Semgrep Rules License v1.0)** in redistributions (`RS-012`). Verify `opengrep/opengrep-rules` license before bundling.
- **Never claim complete security detection.**
- Never pass untrusted repo `.semgrep`/`.gitleaks` executable hooks automatically.

## Acceptance Criteria
- SARIF 2.1.0 output passes official JSON Schema validation.
- Synthetic canary secret, vulnerable lockfile fixture, and SQLi fixture produce `CONFIRMED_SCANNER` with redacted values.
- Missing scanner binary produces `scanner_status: NOT_INSTALLED` and warning (never silent pass).

## Verification
- Offline tests using mocked & real scanner outputs, canary secret leakage tests, SARIF schema validation, and prompt-injection survival tests.

## Handoff Requirements
- Return artifacts, scanner version/license table, and verification evidence via `templates/task-handoff.md` to `quality-security` and `hero-orchestrator`.
