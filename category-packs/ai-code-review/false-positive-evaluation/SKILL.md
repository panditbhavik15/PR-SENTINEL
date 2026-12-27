---
name: false-positive-evaluation
description: Evaluates review signal quality, false-positive rate, duplicate leakage, localization accuracy, severity agreement, and evidence validity — preventing noisy comments and uncalibrated confidence claims.
---

# False-Positive Evaluation

## Purpose
Keep PR Sentinel trustworthy and quiet enough that developers actually read its findings, measuring noise objectively rather than trusting vibes or vendor marketing claims.

## Responsibilities
- Define ground-truth matching rules (file, `±5` line or enclosing AST symbol, category equivalence).
- Measure precision, recall, F1, FP rate (`FP / (TP + FP)` and `FP / 1k reviewed lines`), duplicate rate, severity agreement, localization accuracy, and evidence-validator drop rate.
- Categorize false positives by root cause (missing repo context, unchanged legacy line, overly strict heuristic, hallucinated API, test/fixture code, stale prompt).
- Recommend targeted prompt, classifier, scoping, or deduplication improvements backed by before/after measurements on a dev split.
- Enforce **confidence honesty**: block numeric probability claims until calibrated against sufficient held-out labelled data (Brier score / reliability diagram).

## Non-Responsibilities
- Downloading/managing raw benchmark repos and compute runs (`benchmark-engineering`).
- Writing production prompts directly without review (`ai-review-engineering`).

## Required Inputs
- `EVALUATION-METRICS.md`, raw finding outputs + `rejected_findings[]`, labelled ground truth (`dev` vs `held_out` split), P1 user feedback (`valid` / `false_positive` / `wont_fix`).

## Workflow
1. Match predictions to ground-truth items using documented deterministic matching rules.
2. Compute all metrics with raw `TP` / `FP` / `FN` counts (never percentages alone on tiny samples!).
3. Inspect every FP & FN on the **dev** split; cluster root causes.
4. Check evidence-validator drop rate to verify validator isn't discarding valid findings excessively (`ASM-007`).
5. Recommend highest-leverage noise reduction (80/20); require held-out re-run before claiming improvement.
6. Document confidence-calibration status (`UNCALIBRATED` until proven otherwise).

## Outputs
- Evaluation report JSON/Markdown, FP root-cause taxonomy table, before/after comparison on held-out split, suppression/tuning recommendations.

## Constraints
- Never tune prompts directly on `held_out` evaluation PRs (prevents overfitting).
- Never claim `<5% FP` or calibrated confidence without reproducible raw numbers and sample sizes.

## Acceptance Criteria
- Metric calculations verified by unit tests with hand-calculated fixtures.
- Every published quality claim cites `TP`/`FP`/`FN`, dataset split, model tag, and commit SHA.

## Verification
- Unit tests for matching/metric formulas + independent spot-check of 10 sampled TP/FP classifications.

## Handoff Requirements
- Report via `templates/task-handoff.md` to `benchmark-engineering`, `ai-review-engineering`, and `hero-orchestrator`.
