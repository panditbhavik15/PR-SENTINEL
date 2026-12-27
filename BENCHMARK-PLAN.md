# Benchmark Plan — PR Sentinel

> **Owner:** `benchmark-engineering` (simulated sequentially by HERO)
> **Stage:** `S — SETUP` | **Task:** `PR-016` | **Last updated:** `2026-12-27`
>
> **Integrity rule:** Zero benchmark numbers are invented. All executions remain **`NOT RUN`** until Stage C implements the harness and executes against pinned inputs.

## 1. Objectives
1. Prove (or disprove!) the real operational ceiling of PR Sentinel across changed-line tiers: **500**, **2,500**, **8,000**, **20,000**, and **50,000+ lines** (the 50k+ tier runs only when hardware/time permits).
2. Compare **PR Sentinel (context-grouped + evidence-validated + hybrid scanners)** against:
   - **Baseline A:** Naïve fixed-line chunking (same model, no AST/dependency grouping, no dedup, no evidence validator).
   - **Baseline B:** Deterministic scanners only (`Gitleaks` + `OSV-Scanner` + `Opengrep`/rules — zero LLM cost).
   - **Baseline C (optional when available):** `The-PR-Agent/pr-agent` (MIT) run on the same public PRs with the same model & token budget (record exact version/commit!).
3. Quantify the honest trade-off between **local CPU/GPU open-weight models** (e.g., 3B–7B on host `RS-023`) vs larger 14B/32B or opt-in cloud models (if ever approved).

## 2. Test Tiers

| Tier | Changed Lines (Added + Deleted) | Purpose | Primary Focus | Host Feasibility (`RS-023`: 15.7 GB RAM, CPU-only) |
|---|---|---|---|---|
| **T1 — Small** | ~500 lines (5–15 files) | Fast regression & quality baseline (SmartBear optimal human zone `RS-016`) | Precision, Recall, F1, latency, smoke test | Feasible locally with 3B–7B Ollama & mock |
| **T2 — Boundary** | ~2,500 lines (20–60 files) | The exact cap where the motivating tool skipped the PR | Completeness, grouping quality, dedup, evidence validity | Feasible with mock/scanners; slow with CPU-only LLM |
| **T3 — Target Large** | ~8,000 lines (e.g., ~8,184-line class; 60–250+ files) | Motivating incident + Bitbucket Cloud 8k limit | Zero silent skips, cross-file analysis, `--resume`, API `406` fallback | Pipeline/scanners feasible locally; full LLM run likely needs GPU or opt-in API / long timeout |
| **T4 — Very Large** | ~20,000 lines (200–500 files) | Stress test memory, GitHub 300-file unified-diff `406` fallback, generated-file exclusion | Peak RAM, streaming, partial-result accuracy, crash-resume | Pipeline/mock feasible; LLM requires GPU or budgeted test |
| **T5 — Extreme** | 50,000+ lines | Empirical upper-bound discovery (when resources permit) | Identify exact failure modes & honest documented ceiling | Defer until cloud/GPU runner or owner resources approved |

## 3. Experimental Protocol
1. **Pin every input:** Repo URL, SPDX license, PR number, `base_sha`, `head_sha`, dataset version hash, PR Sentinel commit SHA, model name + quantization tag, scanner versions + ruleset hash, OS/CPU/RAM/GPU specs.
2. **Freeze ground truth before running:** Label bugs/security defects via existing merged follow-up bugfix PRs, verified scanner outputs, and curated benchmarks (`AACR-Bench` / `ReviewBench` subsets where licenses allow — `RS-019`). Document labeler uncertainty!
3. **Zero prompt-overfitting:** Split public PRs into **dev** (prompt iteration) and **held-out test** (reported numbers).
4. **Reproducibility:** Record exact CLI invocation, random seed / `temperature=0`, raw JSON outputs, and wall-clock timestamps. Repeat T1 runs ≥ 3× to report variance if non-deterministic.
5. **Security suite (separate slice):** Include seeded synthetic secrets (fake patterns only), vulnerable pinned dependency fixture (offline OSV fixture), known SQLi/path-traversal/XSS patterns, and **indirect prompt injection comments** attempting suppression & exfiltration.

## 4. Reporting Rules
- Always publish **both** wins and losses (including failures, timeouts, `PENDING`/`FAILED` counts, and hardware bottlenecks).
- Never extrapolate T1 throughput linearly to claim T5 support without actually running T5.
- Never report LLM-generated self-confidence as calibrated probability.
- Update `BASELINE-RESULTS.md` and `PERFORMANCE-REPORT.md` only from saved raw run artifacts.
