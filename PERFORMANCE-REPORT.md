# Performance Report — PR Sentinel

> **Owner:** `benchmark-engineering` (simulated sequentially by HERO)
> **Stage:** `S — SETUP` | **Task:** `PR-016` | **Last updated:** `2026-12-27`
>
> **Status:** Host hardware baseline measured directly (`RS-023`). **All pipeline & model performance benchmarks are `NOT RUN`.**

## 1. Measured Reference Development Host (`RS-023`, measured `2026-12-27`)

| Property | Measured Value |
|---|---|
| OS | Windows 11 (local host) |
| CPU | 13th Gen Intel Core i5-13420H (8 cores / 12 logical processors) |
| System RAM | `15.7 GB` |
| GPU | Intel UHD Graphics (integrated; **no discrete CUDA GPU**) |
| Free Disk | `C: 26.3 GB`, `D: 99.8 GB`, `E: 99.9 GB`, `F: 98.3 GB` |
| Installed tools | Python `3.14.3`, Node `v24.14.1`, npm, Git `2.53.0.windows.1` |
| Missing optional tools | `docker`, `ollama`, `semgrep`/`opengrep`, `gitleaks`, `trivy` |

### Honest Hardware Implications (Truth Mode)
- **Pipeline / Tree-sitter / Scanners:** Expected to fit comfortably within `15.7 GB` RAM on T1–T4 once scanners are installed (to be verified empirically in Stage C).
- **Local LLM inference (CPU-only):** Without a discrete GPU, `Q4_K_M` **14B (~9–10 GB) or 32B (~19–20 GB)** models either leave almost zero KV-cache/OS headroom or do not fit in RAM at all (`RS-015`). Only **3B–7B quantized models (~2–5 GB)** are realistic for local dev smoke testing on this machine, and latency per batch will be substantially slower than GPU inference. Do **not** promise fast CPU-only 8k-line reviews!

## 2. Pipeline & Model Performance Measurements

| Tier | Changed Lines | Engine / Model | Wall Time (s) | `s / 1k LOC` | Tokens In/Out | Peak RAM (MB) | GPU VRAM | Inference Time (s) | Retry / Fail % | Cost | Status |
|---|---|---|---|---|---|---|---|---|---|---|---|
| T1 | ~500 | Mock LLM (pipeline overhead) | `NOT RUN` | `NOT RUN` | `NOT RUN` | `NOT RUN` | `N/A` | `N/A` | `NOT RUN` | `₹0` | `NOT RUN` |
| T1 | ~500 | Ollama local (TBD 3B–7B) | `NOT RUN` | `NOT RUN` | `NOT RUN` | `NOT RUN` | `N/A` (CPU) | `NOT RUN` | `NOT RUN` | `₹0` | `NOT RUN` |
| T2 | ~2,500 | Mock / Ollama local | `NOT RUN` | `NOT RUN` | `NOT RUN` | `NOT RUN` | `N/A` (CPU) | `NOT RUN` | `NOT RUN` | `₹0` | `NOT RUN` |
| T3 | ~8,000 | Mock / Local or GPU / opt-in API | `NOT RUN` | `NOT RUN` | `NOT RUN` | `NOT RUN` | `NOT RUN` | `NOT RUN` | `NOT RUN` | `NOT RUN` | `NOT RUN` |
| T4 | ~20,000 | Mock / GPU or budgeted run | `NOT RUN` | `NOT RUN` | `NOT RUN` | `NOT RUN` | `NOT RUN` | `NOT RUN` | `NOT RUN` | `NOT RUN` | `NOT RUN` |
| T5 | 50,000+ | Resource-gated | `NOT RUN` | `NOT RUN` | `NOT RUN` | `NOT RUN` | `NOT RUN` | `NOT RUN` | `NOT RUN` | `NOT RUN` | `NOT RUN` |

## 3. Proven Operational Limits Statement
> **Current proven maximum PR size:** `NONE YET (Stage S — no code implemented or benchmarked)`. Do not claim 8,000-, 20,000-, or 100,000-line support publicly until reproducible runs populate this table!
