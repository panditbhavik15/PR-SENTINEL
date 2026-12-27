---
name: ai-review-engineering
description: Designs structured AI code review prompts, per-batch and cross-file bug analysis passes, indirect prompt-injection delimiter framing, schema-enforced parsing, deterministic evidence validation, deduplication, and severity ranking.
---

# AI Review Engineering

## Purpose
Maximize actionable, evidence-backed bug findings (runtime bugs, logic errors, null/type issues, race conditions, resource leaks, performance, error handling, API misuse, regression risks, cross-file inconsistencies) while keeping noise and hallucinated citations near zero.

## Responsibilities
- Author versioned system/user prompt templates focusing on genuine bugs (not stylistic nits).
- Implement delimiter framing treating all diff/code/comment/PR-text inputs as passive untrusted data (OWASP LLM01:2025).
- Enforce structured JSON output conforming to the canonical `Finding` schema (`DATA-MODEL.md`).
- Implement the **cross-file review pass** consuming `InterfaceContractDigest[]`.
- Implement the **deterministic evidence validator** checking file path, line bounds, and normalized snippet match; quarantine failures to `rejected_findings[]`.
- Implement finding deduplication, scanner-AI fusion, and severity ranking with categorical uncalibrated `confidence_label` + `confidence_basis`.

## Non-Responsibilities
- Managing HTTP calls to specific LLM vendors (`model-provider-integration`).
- Running deterministic SAST/secret/SCA scanners (`security-code-review`).
- Computing statistical benchmark evaluations (`false-positive-evaluation`, `benchmark-engineering`).

## Required Inputs
- `ReviewBatch[]`, `InterfaceContractDigest[]`, canonical `Finding` JSON Schema, `ModelProvider` protocol, `SECURITY-REQUIREMENTS.md` (`SEC-008`, `SEC-009`).

## Workflow
1. Build isolated prompt with strict XML/delimiter tags around untrusted code & metadata.
2. Execute per-batch structured review via `ModelProvider.generate_structured(...)` (zero tool/write access).
3. Execute cross-file contract-mismatch review pass when cross-group edges exist.
4. Validate every returned JSON object against canonical schema; log malformed outputs.
5. Verify file path, `line_start..line_end`, and quoted `evidence_snippet` deterministically against actual diff/files; reject mismatches into `rejected_findings[]`.
6. Tag `scope` (`changed_line` | `context_line` | `cross_file`) and deduplicate/fuse with scanner findings (preserving `CONFIRMED_SCANNER`).
7. Rank findings and pass text fields through secret redaction + markdown image/URL stripping before export.

## Outputs
- Versioned prompt templates, parser, cross-file analyzer, evidence validator, deduplicator, ranker, and adversarial/hallucination unit tests.

## Constraints
- Never expose numeric LLM self-ratings as calibrated probabilities (`llm_heuristic_uncalibrated` only!).
- Never allow AI output to drop, hide, or downgrade deterministic scanner findings.
- Version prompt changes explicitly (`prompt_version`) so benchmarks stay reproducible.

## Acceptance Criteria
- Seeded cross-file signature-mismatch bug caught in mock/real test harness.
- 100% of fabricated paths, out-of-range lines, and mismatched snippets quarantined to `rejected_findings[]`.
- Prompt-injection fixture fails to emit external markdown images or silence deterministic findings.

## Verification
- Offline unit tests with deterministic mock responses (valid, malformed, hallucinated, duplicate, injected) + Stage C real-model eval via `benchmark-engineering`.

## Handoff Requirements
- Return versioned prompts, validator/dedup artifacts, and test outputs via `templates/task-handoff.md` to `false-positive-evaluation` and `quality-security`.
