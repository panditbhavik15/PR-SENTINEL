# Benchmark Dataset Specification — PR Sentinel

> **Owner:** `benchmark-engineering` (simulated sequentially by HERO)
> **Stage:** `S — SETUP` | **Task:** `PR-016` | **Last updated:** `2026-12-27`
>
> **Status:** Candidate specification only — **zero external PRs downloaded and zero runs executed yet (`NOT RUN`).** Verify each repository's SPDX license and Terms before downloading or quoting snippets (`ASM-006`).

## 1. Existing Open Benchmarks to Evaluate (Primary Sources — `RS-019`)

| Benchmark | Source | Scope Reported | License / Usage Check | Fit for PR Sentinel |
|---|---|---|---|---|
| **AACR-Bench** | `https://github.com/alibaba/aacr-bench` | 50 OSS repos, 10 languages, expert-verified repo-level PRs | **VERIFY LICENSE** before ingesting | High — repo-level functional review (aligns with cross-file bug detection) |
| **GitHub ReviewBench** | GitHub blog/repo (verify exact URL before ingest) | 219 public PRs, 187 repos, 19 languages; grounded + augmented P/R/F1 | **VERIFY LICENSE** before ingesting | High — mirrors real PR size/language distribution |
| **CodeReviewBench** | `withmartian/code-review-benchmark` | Live GitHub PR fix/dismiss behavioral methodology | **VERIFY LICENSE** before ingesting | Medium — methodology useful for P1 feedback/FP metrics |
| **CodeReviewer** (Microsoft) | `microsoft/CodeBERT` / `CodeReviewer` | Earlier 9-language seq2seq review dataset | **VERIFY LICENSE** before ingesting | Low-Medium — legacy text-gen metric focus (BLEU/ROUGE weak for bug finding) |

## 2. PR Sentinel Custom Tiered Dataset Manifest (To Curate in Stage C M4)

Every candidate entry must use a **permissively licensed public repository** (MIT / Apache-2.0 / BSD-3-Clause) and pin immutable `base_sha` / `head_sha`:

| Slice ID | Size Tier | Composition Target | Language Focus (P0) | Ground-Truth Labeling Method | Status |
|---|---|---|---|---|---|
| `DS-T1-PY` | ~500 lines | 5–10 real merged PRs + bugfix follow-ups | Python | Reverted/follow-up bugfix commits + human verification (2 passes) | `PLANNED — NOT CURATED` |
| `DS-T1-TS` | ~500 lines | 5–10 real merged PRs + bugfix follow-ups | TypeScript / JS | Same | `PLANNED — NOT CURATED` |
| `DS-T2-MIX` | ~2,500 lines | 3–5 real feature/refactor PRs (incl. tests + lockfile noise) | Python + TS/JS | Known issues + generated-file exclusion ground truth | `PLANNED — NOT CURATED` |
| `DS-T3-8K` | ~8,000 lines | 2–3 real large PRs (~7k–10k lines, incl. >100 files / generated files) | Python + TS/JS | Completeness ground truth (`git diff --name-status`) + sampled manual review + deterministic scanner baseline | `PLANNED — NOT CURATED` |
| `DS-T4-20K` | ~20,000 lines | 1–2 real >300-file PRs (tests GitHub `406` clone fallback!) | Multi-lang w/ Py/TS | Completeness + performance + peak memory + fallback test | `PLANNED — NOT CURATED` |
| `DS-T5-50K` | 50,000+ lines | 1 real massive migration/monorepo PR (only if compute allows) | Multi-lang | Empirical ceiling & graceful partial-result verification | `DEFERRED — RESOURCE GATED` |
| `DS-SYN-EDGE` | Synthetic | Empty, binary-only, lockfile-only, syntax-error, CRLF/non-UTF-8, rename-only, 5,000-line single file | Mixed | 100% deterministic unit assertions | `PLANNED — STAGE C M1` |
| `DS-SEC-SEED` | Synthetic + OSS fixtures | Fake-pattern secrets (never real creds!), known vulnerable lockfile (OSV fixture), SQLi/XSS/SSRF/authz bugs, indirect prompt injection comments | Python + TS/JS | Known exact line/CWE/expected provenance (`CONFIRMED_SCANNER` vs `AI_HYPOTHESIS`) | `PLANNED — STAGE C M3` |

## 3. Data Hygiene & Ethics
- **Zero real credentials:** All secret fixtures use unmistakably fake canary patterns (e.g., clearly marked test fixtures matching detector regexes without being active tokens).
- **Split discipline:** Maintain `dev` vs `held_out` tags in the JSON manifest so prompt tuning never contaminates reported benchmarks.
- **No scraped private code:** Public OSI-licensed repos only; attribute repo URL, commit SHAs, and license in manifest metadata.
- **Store metadata, not giant repo mirrors:** Download clones dynamically by SHA into a gitignored cache directory to keep the PR Sentinel repo lean.
