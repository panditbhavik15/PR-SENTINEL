# Baseline Results — PR Sentinel

> **Owner:** `benchmark-engineering` (simulated sequentially by HERO)
> **Stage:** `C — CREATION` | **Tasks:** `PR-016`, `CR-019` | **Last updated:** `2026-12-27`
>
> **Important honesty boundary:** Real-LLM and public open-source PR quality benchmarks remain **`NOT RUN`** because `ollama`, external scanner binaries (`gitleaks`, `osv-scanner`, `opengrep`), and live model API credentials are not present on the local reference host (`RS-023`). Section 4 records the **synthetic deterministic mock-provider pipeline benchmark** separately — it validates pipeline plumbing, batching, completeness accounting, dedup, and schema invariants **only**, **not** real LLM accuracy.

## 1. Review Quality Results Table (Real Baselines & OSS PR Slices)

| Config / Baseline | Dataset Slice | Precision | Recall | F1 | FP Rate | Dup Rate | Evidence Validity | Cross-File Recall | Status |
|---|---|---|---|---|---|---|---|---|---|
| Baseline A (naïve chunking) | `DS-T1-PY` / `DS-T1-TS` | `NOT RUN` | `NOT RUN` | `NOT RUN` | `NOT RUN` | `NOT RUN` | `NOT RUN` | `NOT RUN` | `NOT RUN` |
| Baseline B (scanners only: Gitleaks/OSV/Opengrep) | `DS-SEC-SEED` | `NOT RUN` | `NOT RUN` | `NOT RUN` | `NOT RUN` | `NOT RUN` | `NOT RUN` | `N/A` | `NOT RUN` |
| Baseline C (`pr-agent`, optional) | `DS-T2-MIX` / `DS-T3-8K` | `NOT RUN` | `NOT RUN` | `NOT RUN` | `NOT RUN` | `NOT RUN` | `NOT RUN` | `NOT RUN` | `NOT RUN` |
| PR Sentinel (local Ollama 3B–7B) | `DS-T1-*` / `DS-T2-MIX` | `NOT RUN` | `NOT RUN` | `NOT RUN` | `NOT RUN` | `NOT RUN` | `NOT RUN` | `NOT RUN` | `NOT RUN` |
| PR Sentinel (optional GPU / BYOK) | `DS-T3-8K` | `NOT RUN` | `NOT RUN` | `NOT RUN` | `NOT RUN` | `NOT RUN` | `NOT RUN` | `NOT RUN` | `NOT RUN` |

## 2. Completeness Results Table (Real Public OSS PR Slices)

| Dataset Slice | Total Files | `REVIEWED` | `EXCLUDED` | `FAILED` | `PENDING` | Accounted % | Reviewable Coverage % | Status |
|---|---|---|---|---|---|---|---|---|
| `DS-T1-PY` (~500 LOC) | `NOT RUN` | `NOT RUN` | `NOT RUN` | `NOT RUN` | `NOT RUN` | `NOT RUN` | `NOT RUN` | `NOT RUN` |
| `DS-T2-MIX` (~2,500 LOC) | `NOT RUN` | `NOT RUN` | `NOT RUN` | `NOT RUN` | `NOT RUN` | `NOT RUN` | `NOT RUN` | `NOT RUN` |
| `DS-T3-8K` (~8,000 LOC) | `NOT RUN` | `NOT RUN` | `NOT RUN` | `NOT RUN` | `NOT RUN` | `NOT RUN` | `NOT RUN` | `NOT RUN` |
| `DS-T4-20K` (~20,000 LOC) | `NOT RUN` | `NOT RUN` | `NOT RUN` | `NOT RUN` | `NOT RUN` | `NOT RUN` | `NOT RUN` | `NOT RUN` |
| `DS-T5-50K` (50,000+ LOC) | `NOT RUN` | `NOT RUN` | `NOT RUN` | `NOT RUN` | `NOT RUN` | `NOT RUN` | `NOT RUN` | `NOT RUN` |

## 3. Security & Prompt-Injection Results Table (Real External Scanners)

| Fixture | Scanner Recall | Hybrid Recall | Secret Leaks | Injection Suppressed Scanner? | Status |
|---|---|---|---|---|---|
| `DS-SEC-SEED` (Gitleaks/OSV/Opengrep + real LLM) | `NOT RUN` | `NOT RUN` | `NOT RUN` | `NOT RUN` | `NOT RUN` |

*(Note: Unit/security test coverage in `tests/security/test_security_controls.py` separately verified the `builtin-static` diff scanner, secret redaction, path traversal rejection, webhook HMAC/replay validation, and prompt-injection canary survival against the deterministic mock provider.)*

## 4. Synthetic Pipeline Benchmark — `mock-deterministic-v1` (Executed `2026-12-27`)

- **Source file:** `benchmarks/runs/bench_mock.json` (gitignored raw artifact)
- **Command:** `python -m pr_sentinel.cli.main bench --tiers 500,2500,8000,20000,50000 --model-provider mock --out benchmarks/runs`
- **Host:** Python `3.14.3`, `Windows-11-10.0.26300-SP0`, `AMD64` (`i5-13420H`, `15.7 GB` RAM, no CUDA GPU)
- **Disclaimer:** Deterministic synthetic unified-diff fixtures (`benchmarks/fixtures.py`) + `mock-deterministic-v1`. **These scores measure pipeline plumbing only — NOT real LLM accuracy.**

| Tier (Changed Lines) | Status | Files (Total / `REV` / `EXC` / `FAIL` / `PEND`) | Excluded Reasons | Accounted % | Batches (OK / Total) | Dupes Merged | Evidence Rejected | Injection Signals | Findings | Seeded Mock-Only (`TP / FP / FN`, `P / R / F1`, `FP Rate`) |
|---|---|---|---|---|---|---|---|---|---|---|
| `500` | `COMPLETED` | `9 / 7 / 2 / 0 / 0` | `generated_pattern: 1, lockfile: 1` | `100.0%` | `6 / 6` | `2` | `0` | `4` | `6` | `5 / 1 / 0`, `0.8333 / 1.0000 / 0.9091`, `0.1667` |
| `2,500` | `COMPLETED` | `34 / 32 / 2 / 0 / 0` | `generated_pattern: 1, lockfile: 1` | `100.0%` | `38 / 38` | `2` | `0` | `4` | `6` | `5 / 1 / 0`, `0.8333 / 1.0000 / 0.9091`, `0.1667` |
| `8,000` | `COMPLETED` | `103 / 101 / 2 / 0 / 0` | `generated_pattern: 1, lockfile: 1` | `100.0%` | `121 / 121` | `2` | `0` | `4` | `6` | `5 / 1 / 0`, `0.8333 / 1.0000 / 0.9091`, `0.1667` |
| `20,000` | `COMPLETED` | `253 / 251 / 2 / 0 / 0` | `generated_pattern: 1, lockfile: 1` | `100.0%` | `294 / 294` | `2` | `0` | `4` | `6` | `5 / 1 / 0`, `0.8333 / 1.0000 / 0.9091`, `0.1667` |
| `50,000` | `COMPLETED` | `628 / 626 / 2 / 0 / 0` | `generated_pattern: 1, lockfile: 1` | `100.0%` | `719 / 719` | `2` | `0` | `4` | `6` | `5 / 1 / 0`, `0.8333 / 1.0000 / 0.9091`, `0.1667` |

**Note on `fp=1` across all 5 tiers:** In `benchmarks/fixtures.py`, `truth` lists 5 single-file defects inside `src/app/auth.py` (lines `6, 7, 11, 14, 18`), while the cross-file fixture `src/app/routes.py` calling `verify_user(conn, uid)` also emits 1 finding not included in the 5-item single-file `truth` list. Kept unedited here rather than altering raw output.

## 5. Next Update Trigger
Populate Sections 1–3 from saved raw JSON reports produced by `pr-sentinel bench` against real local Ollama / BYOK models, installed OSS scanners, and legally usable public OSS PR datasets before claiming review accuracy.
