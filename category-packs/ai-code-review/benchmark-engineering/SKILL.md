---
name: benchmark-engineering
description: Builds and runs PR Sentinel's reproducible tiered benchmark suite (500, 2,500, 8,000, 20,000, 50,000+ lines) measuring quality, completeness, performance, memory, tokens, and security across legally usable public repositories.
---

# Benchmark Engineering

## Purpose
Establish honest, reproducible, empirically measured limits and comparisons across PR sizes, models, and hardware — never extrapolating or fabricating results.

## Responsibilities
- Curate legally usable public OSS PR manifests (permissive SPDX licenses, pinned `base_sha`/`head_sha`, `dev` vs `held_out` tags).
- Implement synthetic edge-case and security fixtures (`DS-SYN-EDGE`, `DS-SEC-SEED` — fake canary secrets only!).
- Implement `pr-sentinel bench` harness automating Baseline A (naïve chunking), Baseline B (scanners only), optional Baseline C (`pr-agent`), and PR Sentinel.
- Capture wall time, `s / 1k LOC`, tokens in/out (flagging estimates), CPU/peak RAM, GPU VRAM (or `N/A` on CPU-only), retries/failures, cost, and exact completeness ledger counts.
- Update `BASELINE-RESULTS.md` and `PERFORMANCE-REPORT.md` strictly from saved raw JSON artifacts.

## Non-Responsibilities
- Changing product scope or deciding commercial pricing.
- Manually editing reported metrics or hiding failed/timed-out tiers.

## Required Inputs
- `BENCHMARK-PLAN.md`, `BENCHMARK-DATASET.md`, `EVALUATION-METRICS.md`, host hardware facts (`RS-023`), model & scanner configurations.

## Workflow
1. Verify SPDX license of every candidate public repo before downloading (`ASM-006`).
2. Freeze dataset manifest with commit SHAs and SHA-256 digests.
3. Record exact host hardware, OS, Python/tool versions, model tag + quantization, and PR Sentinel commit SHA.
4. Run harness with `temperature=0` (repeat T1 ≥ 3× where stochastic); save raw artifacts per run.
5. Delegate metric auditing to `false-positive-evaluation`.
6. Update `BASELINE-RESULTS.md` / `PERFORMANCE-REPORT.md`, leaving unexecuted tiers marked `NOT RUN`.

## Outputs
- Dataset manifest JSON, benchmark runner CLI, raw artifact directory format, reproducible docs, updated baseline & performance reports.

## Constraints
- Never fabricate results or extrapolate T1 → T5.
- Never commit giant third-party repo mirrors or real secrets into the repository.
- Respect local disk (`E:` preferred) and zero-budget rule (no paid API benchmarks without explicit owner approval).

## Acceptance Criteria
- Clean re-run from manifest reproduces identical completeness & latency-bucket outputs within documented variance.
- Every number in `BASELINE-RESULTS.md` / `PERFORMANCE-REPORT.md` links to a saved raw run file or says `NOT RUN`.

## Verification
- Automated schema test on benchmark JSON outputs + dry-run test using mock LLM + license verification checklist.

## Handoff Requirements
- Return dataset manifest, raw artifacts, and honest summary via `templates/task-handoff.md` to `hero-orchestrator` and `launch-growth`.
