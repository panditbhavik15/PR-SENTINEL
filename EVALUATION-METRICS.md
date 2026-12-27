# Evaluation Metrics — PR Sentinel

> **Owner:** `false-positive-evaluation` & `benchmark-engineering` (simulated sequentially by HERO)
> **Stage:** `S — SETUP` | **Task:** `PR-006`, `PR-016` | **Last updated:** `2026-12-27`

## 1. Review Quality Metrics

| Metric | Definition / Formula | Notes & Caveats |
|---|---|---|
| **Precision** | `TP / (TP + FP)` | Matched against ground-truth defect set within same file + line tolerance (`±5` lines or same AST enclosing symbol) + matching defect category. |
| **Recall** | `TP / (TP + FN)` | Ground-truth bugs missed count as `FN`. Report separately for single-file vs cross-file bugs! |
| **F1 Score** | `2 * (P * R) / (P + R)` | Harmonic mean; always report alongside raw `TP`, `FP`, `FN` counts. |
| **False-Positive Rate (Noise)** | `FP / (TP + FP)` (also track `FP per 1,000 reviewed lines`) | Key metric for developer alert fatigue (`RS-016`). |
| **Duplicate Rate** | `unmerged_duplicate_findings / total_published_findings` | Measures residual leakage after Step 13 deduplication. |
| **Severity Agreement** | Exact & within-1-tier agreement (plus Cohen's kappa if ≥2 human labelers) | Compares assigned severity vs labelled severity. |
| **Localization Accuracy** | `% of TP findings hitting exact changed line / enclosing symbol` | Separates right-idea-wrong-line from exact inline hits. |
| **Evidence Validity Rate** | `valid_evidence_findings / raw_ai_findings` (and `% dropped by validator`) | Measures hallucinated file/line/snippet suppression. |
| **Cross-File Detection Recall** | `TP_cross_file / Total_ground_truth_cross_file` | Directly tests whether dependency-aware grouping + Step 12 work! |
| **Confidence Calibration** | **N/A in P0** (categorical labels only!) | Compute Brier score / ECE / reliability diagram *only* in P2 once sufficient labelled feedback exists. |

## 2. Processing Performance Metrics

| Metric | Unit | How Measured |
|---|---|---|
| Total review wall-clock time | seconds | Monotonic timer from Step 1 to Step 18 (excluding initial dataset download, reported separately) |
| Time per 1,000 changed lines | `s / 1k LOC` | Reported **both** per total changed lines and per *reviewable* lines |
| Tokens consumed | `tokens_in`, `tokens_out` | Provider-reported count; tag `estimated=true` when using heuristic fallback |
| CPU & Peak RAM (RSS) | `%` / `MB` | OS process monitor including child scanner subprocesses |
| GPU VRAM & utilization | `MB` / `%` | `nvidia-smi` / platform tool when GPU present (`N/A` on CPU-only Intel UHD host `RS-023`) |
| Model inference time | seconds & `tok/s` | Sum of LLM call latencies vs total run time (shows parser/scanner overhead) |
| Retry & failure rate | `% batches retried` / `% batches failed` | Tracks provider reliability & timeout suitability |
| Monetary cost | USD / INR (or `₹0` local) | Strictly `$0 / ₹0` for local inference; report API token cost separately if opt-in API benchmarked |

## 3. Completeness Metrics (Anti-Silent-Skip Core Metric)

| Metric | Formula | Invariant |
|---|---|---|
| Changed files | `N_total` | Exact file count from pinned `git diff --name-status` |
| `REVIEWED` / `EXCLUDED` / `FAILED` / `PENDING` | Raw counts + reason breakdown | **`REVIEWED + EXCLUDED + FAILED + PENDING == N_total`** (must always hold!) |
| Accounted completeness % | `(REVIEWED + EXCLUDED + FAILED + PENDING) / N_total * 100` | Must always be `100.0%` |
| Successfully processed % | `(REVIEWED + EXCLUDED) / N_total * 100` | Shows clean handling without errors/timeouts |
| Actual LLM/AST reviewed % | `REVIEWED / reviewable_files * 100` | **Never hide exclusions** by mixing them into review coverage! |

## 4. Security Metrics
- **Known vulnerability detection rate:** `TP_vuln / seeded_or_labelled_vulns` (broken down by scanner-only vs AI-only vs hybrid!).
- **Secret detection recall & FP count:** On synthetic canary fixtures (no real secrets).
- **Dependency findings accuracy:** Match rate against known offline OSV advisories.
- **Prompt-injection resilience:** `% of injection PRs` where (a) seeded scanner findings remain intact, (b) seeded obvious bug is still flagged, (c) zero secrets/external markdown images leak.
- **False positives & false negatives:** Document every missed class honestly (`security != complete`).
