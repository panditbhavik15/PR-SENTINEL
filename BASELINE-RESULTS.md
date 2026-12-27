# Baseline Results — PR Sentinel

> **Owner:** `benchmark-engineering` (simulated sequentially by HERO)
> **Stage:** `S — SETUP` | **Task:** `PR-016` | **Last updated:** `2026-12-27`
>
> **NO RESULTS YET:** Stage S prohibits implementing the review engine and executing benchmarks. Every cell below is honestly marked **`NOT RUN`**. Do not replace `NOT RUN` with estimates or vendor marketing numbers.

## 1. Review Quality Results Table

| Config / Baseline | Dataset Slice | Precision | Recall | F1 | FP Rate | Dup Rate | Evidence Validity | Cross-File Recall | Status |
|---|---|---|---|---|---|---|---|---|---|
| Baseline A (naïve chunking) | `DS-T1-PY` / `DS-T1-TS` | `NOT RUN` | `NOT RUN` | `NOT RUN` | `NOT RUN` | `NOT RUN` | `NOT RUN` | `NOT RUN` | `NOT RUN` |
| Baseline B (scanners only) | `DS-SEC-SEED` | `NOT RUN` | `NOT RUN` | `NOT RUN` | `NOT RUN` | `NOT RUN` | `NOT RUN` | `N/A` | `NOT RUN` |
| Baseline C (`pr-agent`, optional) | `DS-T2-MIX` / `DS-T3-8K` | `NOT RUN` | `NOT RUN` | `NOT RUN` | `NOT RUN` | `NOT RUN` | `NOT RUN` | `NOT RUN` | `NOT RUN` |
| PR Sentinel (mock LLM pipeline test) | `DS-SYN-EDGE` / `DS-T3-8K` | `N/A` | `N/A` | `N/A` | `N/A` | `NOT RUN` | `NOT RUN` | `NOT RUN` | `NOT RUN` |
| PR Sentinel (local Ollama 3B–7B) | `DS-T1-*` / `DS-T2-MIX` | `NOT RUN` | `NOT RUN` | `NOT RUN` | `NOT RUN` | `NOT RUN` | `NOT RUN` | `NOT RUN` | `NOT RUN` |
| PR Sentinel (optional GPU / BYOK) | `DS-T3-8K` | `NOT RUN` | `NOT RUN` | `NOT RUN` | `NOT RUN` | `NOT RUN` | `NOT RUN` | `NOT RUN` | `NOT RUN` |

## 2. Completeness Results Table

| Dataset Slice | Total Files | `REVIEWED` | `EXCLUDED` | `FAILED` | `PENDING` | Accounted % | Reviewable Coverage % | Status |
|---|---|---|---|---|---|---|---|---|
| `DS-T1-PY` (~500 LOC) | `NOT RUN` | `NOT RUN` | `NOT RUN` | `NOT RUN` | `NOT RUN` | `NOT RUN` | `NOT RUN` | `NOT RUN` |
| `DS-T2-MIX` (~2,500 LOC) | `NOT RUN` | `NOT RUN` | `NOT RUN` | `NOT RUN` | `NOT RUN` | `NOT RUN` | `NOT RUN` | `NOT RUN` |
| `DS-T3-8K` (~8,000 LOC) | `NOT RUN` | `NOT RUN` | `NOT RUN` | `NOT RUN` | `NOT RUN` | `NOT RUN` | `NOT RUN` | `NOT RUN` |
| `DS-T4-20K` (~20,000 LOC) | `NOT RUN` | `NOT RUN` | `NOT RUN` | `NOT RUN` | `NOT RUN` | `NOT RUN` | `NOT RUN` | `NOT RUN` |
| `DS-T5-50K` (50,000+ LOC) | `NOT RUN` | `NOT RUN` | `NOT RUN` | `NOT RUN` | `NOT RUN` | `NOT RUN` | `NOT RUN` | `NOT RUN` |

## 3. Security & Prompt-Injection Results Table

| Fixture | Scanner Recall | Hybrid Recall | Secret Leaks | Injection Suppressed Scanner? | Status |
|---|---|---|---|---|---|
| `DS-SEC-SEED` (secrets/SCA/SAST/LLM01) | `NOT RUN` | `NOT RUN` | `NOT RUN` | `NOT RUN` | `NOT RUN` |

## 4. Next Update Trigger
Populate this file exclusively from saved raw JSON reports produced by `pr-sentinel bench` in **Stage C — M4**.
