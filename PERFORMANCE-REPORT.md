# Performance Report — PR Sentinel

> **Owner:** `benchmark-engineering` (simulated sequentially by HERO)
> **Stage:** `C — CREATION` | **Tasks:** `PR-016`, `CR-019` | **Last updated:** `2026-12-27`
>
> **Status:** Host hardware baseline measured directly (`RS-023`). **Synthetic deterministic mock-provider pipeline overhead has been measured across `500`–`50,000` changed lines (`benchmarks/runs/bench_mock.json`). All real-LLM, GPU, BYOK, and external-scanner benchmarks remain `NOT RUN`.**

## 1. Measured Reference Development Host (`RS-023`, measured `2026-12-27`)

| Property | Measured Value |
|---|---|
| OS | Windows 11 (`Windows-11-10.0.26300-SP0`, `AMD64`) |
| CPU | 13th Gen Intel Core i5-13420H (8 cores / 12 logical processors) |
| System RAM | `15.7 GB` |
| GPU | Intel UHD Graphics (integrated; **no discrete CUDA GPU**) |
| Free Disk | `C: 26.3 GB`, `D: 99.8 GB`, `E: 99.9 GB`, `F: 98.3 GB` |
| Installed tools | Python `3.14.3`, Node `v24.14.1`, npm, Git `2.53.0.windows.1` |
| Missing optional tools | `docker`, `ollama`, `semgrep`/`opengrep`, `gitleaks`, `osv-scanner`, `trivy` |

### Honest Hardware Implications (Truth Mode)
- **Pipeline / Tree-sitter / ledger / batching:** Measured comfortably fast on CPU with Python `3.14.3` up to `50,000` synthetic changed lines using `mock-deterministic-v1`.
- **Local LLM inference (CPU-only):** Without a discrete GPU, `Q4_K_M` **14B (~9–10 GB) or 32B (~19–20 GB)** models either leave minimal KV-cache/OS headroom or do not fit in RAM (`RS-015`). Only **3B–7B quantized models (~2–5 GB)** are realistic for local dev smoke testing on this machine, and latency per batch will be orders of magnitude slower than the mock pipeline numbers below. Do **not** extrapolate mock timings into real LLM latency!

## 2. Pipeline & Model Performance Measurements

### A. Synthetic Pipeline Overhead — `mock-deterministic-v1` (Executed `2026-12-27`)
*Source: `benchmarks/runs/bench_mock.json` (gitignored). `tokens_in`/`tokens_out` are character-based **estimates** (`tokens_estimated: true`). `peak_rss_mb` is omitted/unavailable on Windows because Python's POSIX `resource` module is absent.*

| Tier | Changed Lines | Engine / Model | Wall Time (s) | `s / 1k LOC` | Est. Tokens In / Out | Batches (OK / Total) | Retry / Fail % | Cost | Status |
|---|---|---|---|---|---|---|---|---|---|
| T1 | `500` | `mock-deterministic-v1` (pipeline overhead) | `0.0291` | `0.0582` | `16,650 / 1,016` | `6 / 6` | `0.0%` | `₹0` | `MEASURED (MOCK)` |
| T2 | `2,500` | `mock-deterministic-v1` (pipeline overhead) | `0.1183` | `0.0473` | `103,114 / 1,208` | `38 / 38` | `0.0%` | `₹0` | `MEASURED (MOCK)` |
| T3 | `8,000` | `mock-deterministic-v1` (pipeline overhead) | `0.3732` | `0.0466` | `337,065 / 1,706` | `121 / 121` | `0.0%` | `₹0` | `MEASURED (MOCK)` |
| T4 | `20,000` | `mock-deterministic-v1` (pipeline overhead) | `1.0412` | `0.0521` | `848,815 / 2,744` | `294 / 294` | `0.0%` | `₹0` | `MEASURED (MOCK)` |
| T5 | `50,000` | `mock-deterministic-v1` (pipeline overhead) | `4.2752` | `0.0855` | `2,127,492 / 5,294` | `719 / 719` | `0.0%` | `₹0` | `MEASURED (MOCK)` |

### B. Real Local / GPU / BYOK Model Runs (Not Executed Yet)

| Tier | Changed Lines | Engine / Model | Wall Time (s) | `s / 1k LOC` | Tokens In/Out | Peak RAM (MB) | GPU VRAM | Inference Time (s) | Retry / Fail % | Cost | Status |
|---|---|---|---|---|---|---|---|---|---|---|---|
| T1 | ~500 | Ollama local (TBD 3B–7B) | `NOT RUN` | `NOT RUN` | `NOT RUN` | `NOT RUN` | `N/A` (CPU) | `NOT RUN` | `NOT RUN` | `₹0` | `NOT RUN` |
| T2 | ~2,500 | Ollama local (TBD 3B–7B) | `NOT RUN` | `NOT RUN` | `NOT RUN` | `NOT RUN` | `N/A` (CPU) | `NOT RUN` | `NOT RUN` | `₹0` | `NOT RUN` |
| T3 | ~8,000 | Local or GPU / opt-in API | `NOT RUN` | `NOT RUN` | `NOT RUN` | `NOT RUN` | `NOT RUN` | `NOT RUN` | `NOT RUN` | `NOT RUN` | `NOT RUN` |
| T4 | ~20,000 | GPU or budgeted run | `NOT RUN` | `NOT RUN` | `NOT RUN` | `NOT RUN` | `NOT RUN` | `NOT RUN` | `NOT RUN` | `NOT RUN` | `NOT RUN` |
| T5 | 50,000+ | Resource-gated | `NOT RUN` | `NOT RUN` | `NOT RUN` | `NOT RUN` | `NOT RUN` | `NOT RUN` | `NOT RUN` | `NOT RUN` | `NOT RUN` |

## 3. Proven Operational Limits Statement
> - **Pipeline plumbing only (no LLM, no external scanners, synthetic diffs):** Measured up to **`50,000` changed lines** (`628` files, `719` batches, `4.2752s` total, `100.0%` file accounting, `0` failed batches) on Windows 11 / i5-13420H / `15.7 GB` RAM (`peak_rss_mb` not captured on Windows).
> - **Real LLM + external scanner end-to-end maximum PR size:** **`NONE YET`** — `ollama` and external scanner binaries are not installed on the local host. Do not claim 8,000-, 20,000-, or 100,000-line real-LLM review capability publicly until reproducible real-model runs populate Section 2B!
