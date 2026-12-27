# System Design — Large PR Processing Pipeline

> **Owner:** `software-engineering` & `large-pr-analysis` (simulated sequentially by HERO)
> **Stage:** `S — SETUP` | **Task:** `PR-005`, `PR-012` | **Last updated:** `2026-12-27`
>
> **Core rule:** Never silently skip a file. Never substitute blind fixed-line chunking for syntax- and dependency-aware grouping. Never claim unlimited PR size before benchmarks prove actual ceilings.

## 1. End-to-End 18-Step Processing Pipeline

```mermaid
flowchart TD
  S1["1. Receive PR/MR event"] --> S2["2. Authenticate & validate"]
  S2 --> S3["3. Fetch metadata & files<br/>(API + git-clone fallback)"]
  S3 --> S4["4. Normalize diffs"]
  S4 --> S5["5. Classify files + init ledger"]
  S5 --> S6["6. Parse supported languages<br/>(Tree-sitter CST)"]
  S6 --> S7["7. Collect repo context"]
  S7 --> S8["8. Extract symbols & dependencies"]
  S8 --> S9["9. Group related changes"]
  S9 --> S10["10. Build context-aware batches"]
  S10 --> S11["11. Review individual batches<br/>+ deterministic scanners"]
  S11 --> S12["12. Cross-file analysis"]
  S12 --> S13["13. Deduplicate findings"]
  S13 --> S14["14. Validate evidence & lines"]
  S14 --> S15["15. Rank findings & redact secrets"]
  S15 --> S16["16. Produce unified results"]
  S16 --> S17["17. Publish or display<br/>(dry-run default)"]
  S17 --> S18["18. Report completeness ledger"]
```

| Step | Input → Output | Failure / Limit Handling | Checkpoint |
|---|---|---|---|
| **1. Receive event** | CLI args / Action event / P1 webhook → `ReviewTrigger` | Reject malformed payloads immediately (`400`/non-zero exit). | Create `review_run` row (`PENDING`). |
| **2. Authenticate & validate** | Trigger + credentials → `ValidatedRunRequest` | Verify HMAC/webhook secret (P1), check repo allowlist, block SSRF/private IPs unless explicitly configured, enforce minimal read scopes. | Log event ID (idempotency key). |
| **3. Fetch metadata & changed files** | `ValidatedRunRequest` → raw file list + diffs/commits | GitHub unified diff `406` / >300 files, Bitbucket >8,000 lines / 200 files, or GitLab truncated patches trigger **shallow/blobless git fetch** (`git diff --no-ext-diff --no-textconv`) if clone enabled. If clone disabled/fails, mark affected files `FAILED (api_limit_no_clone_fallback)`. | Persist file inventory before processing starts. |
| **4. Normalize diffs** | Provider patch / unified diff → canonical `NormalizedDiff` | Parse into structured files + hunks with old/new line numbers; handle renames, copies, CRLF/LF, mode changes, non-UTF-8 (fallback decode or `EXCLUDED: binary_or_non_utf8`). Validate paths reject `..` / absolute paths / symlink escapes. | Hash `diff_sha256` for cache/resume identity. |
| **5. Classify files** | `NormalizedDiff` → `FileStatusLedger` (all files `PENDING` or `EXCLUDED`) | Deterministic classification rules (see Section 2). Every excluded file carries exact `reason_code` + matched rule. | Commit initial ledger (**invariant:** `len(ledger) == len(changed_files)`). |
| **6. Parse supported languages** | Reviewable files → Tree-sitter CST (Py, TS/JS in P0) | Syntax errors tolerated (Tree-sitter error-recovery nodes). Per-file parse timeout (default 2s) and max file byte limit (default 1 MB raw source). Unsupported languages drop to hunk+enclosing-line fallback (marked `parse_mode=text_fallback`, still reviewed!). | Record `parse_mode` & parse errors. |
| **7. Collect repository context** | Changed paths + base/head refs → bounded context bundle | Read full modified files up to budget; pull `README`/config/type-stub metadata if small; never load entire monorepo into memory. Enforce path sandbox. | Cache file hashes in run workspace. |
| **8. Identify symbols & dependencies** | CST + repo imports → `DependencyGraph` | Extract defined/modified functions, classes, exports, imports, and call sites (lightweight AST/import resolution, no compiler execution). Bound graph traversal depth (default 2 hops). | Store node/edge adjacency JSON. |
| **9. Group related changes** | Changed symbols + `DependencyGraph` → `ChangeGroup[]` | Cluster using connected components on import/call/test-pair edges + directory cohesion (e.g., `auth.py` + `test_auth.py` + `routes/auth.py`). Prevent huge connected blobs from blowing budgets by splitting by subdirectory/module boundary while recording cross-group interface edges! | Persist `group_id` membership. |
| **10. Build context-aware batches** | `ChangeGroup[]` + model context limit → `ReviewBatch[]` | Reserve fixed headroom: system prompt + schema + safety delimiters + expected output tokens (typically 25–35% of window). Pack enclosing AST units intact; split oversized single functions *only* at statement/block boundaries with explicit overlap + `split_part` metadata. Estimate tokens with provider tokenizer (or conservative char/token heuristic with 15% safety margin). | Persist ordered batches + `token_estimate` + `input_hash`. |
| **11. Review individual changes (+ scanners)** | `ReviewBatch[]` + repo files → raw `Finding[]` | Run deterministic security scanners **in parallel/isolated subprocesses** (Gitleaks, OSV-Scanner, Opengrep/Semgrep CE engine) independent of LLM success. Execute LLM batches with bounded concurrency, retry (max 3 with exponential backoff + jitter on `429`/5xx/transient), timeout, and circuit breaker. | Persist batch result immediately so `--resume` skips `REVIEWED` batches! |
| **12. Cross-file analysis** | Modified exported signatures + symbol graph + batch summaries → cross-file `Finding[]` | Build compact **interface-contract digest** (changed function signatures, return/param types, API routes, DB schema changes, callers across groups) and inspect mismatches (e.g., renamed field still accessed in caller, changed async/sync contract, missing auth middleware). | Persist cross-file summary record. |
| **13. Deduplicate findings** | Raw AI + scanner + cross-file `Finding[]` → merged `Finding[]` | Cluster by `(canonical_file, line_window ±3, normalized_category, fingerprint/embedding-free token Jaccard similarity)`. Merge preserving strongest provenance (`CONFIRMED_SCANNER` > `NEEDS_VERIFICATION` > `AI_HYPOTHESIS`) and all source tool IDs. | Record `duplicate_merged_count`. |
| **14. Validate evidence & line locations** | Merged `Finding[]` + actual diffs/head/base files → verified `Finding[]` + `rejected[]` | Confirm `file_path` exists in PR/repo, `line_start..line_end` is in bounds, and `evidence_snippet` matches normalized lines at/near cited location. Check whether finding is on a modified line vs unchanged context (tag `scope: changed_line | context_line`). Drop/quarantine fabricated citations to audit log (never publish as verified!). | Record `evidence_dropped_count` & reasons. |
| **15. Rank findings & redact secrets** | Verified `Finding[]` → ordered, redacted `Finding[]` | Rank by `(severity, provenance_weight, changed_line_first, bug_impact_category)`. Run secret-redaction regex/Gitleaks-match masker over *all* quoted snippets, explanations, and suggested fixes. Strip untrusted external markdown image links (`![]()`). | Ensure zero dummy/real tokens remain. |
| **16. Produce unified results** | Ranked findings + ledger + telemetry → `ReviewReport` | Generate canonical JSON, Markdown summary (with completeness table first), and OASIS SARIF 2.1.0 (security subset). Emit honest `partial: true` flag if any files remain `FAILED` or `PENDING`. | Validate JSON + SARIF schemas. |
| **17. Publish or display** | `ReviewReport` → terminal/file OR GitHub PR comment | **Default `--dry-run`** (never mutate remote PR without `--publish`). Respect provider comment/rate limits; use hidden HTML marker (`<!-- pr-sentinel:run-key -->`) for idempotent updates; cap inline spam (e.g., top N inline + full report in summary/artifact). | Store published comment IDs. |
| **18. Report processing completeness** | `FileStatusLedger` → final summary & exit code | Print exact counts & percentage: `total`, `REVIEWED`, `EXCLUDED` (grouped by reason), `FAILED` (grouped by reason), `PENDING`, plus `processed_pct = (REVIEWED + EXCLUDED) / total` AND separate `reviewed_pct = REVIEWED / reviewable_files` (never inflate coverage by hiding exclusions!). | Persist final run summary. |

## 2. Generated-File & Exclusion Policy (Transparent, Configurable)

All exclusions **must** appear in the ledger with `status: EXCLUDED`, `reason_code`, and `matched_rule`. Default policy (overridable via `.pr-sentinel.yml`):

| Class | Examples | Default Policy | Note |
|---|---|---|---|
| **Lockfiles** | `package-lock.json`, `pnpm-lock.yaml`, `yarn.lock`, `poetry.lock`, `uv.lock`, `Cargo.lock`, `go.sum` | `EXCLUDED (lockfile)` for LLM review; **STILL SCANNED by OSV-Scanner / SCA**! | Crucial nuance: excluding from LLM saves tokens *without* blinding dependency security! |
| **Generated code** | `*.pb.go`, `*_pb2.py`, `*.g.dart`, files with `@generated` / `Code generated ... DO NOT EDIT` header | `EXCLUDED (generated_header / pattern)` | Header check inspects first 10 lines only; user can opt-in to review generated files. |
| **Minified / bundled assets** | `*.min.js`, `*.min.css`, `dist/**`, `build/**`, single-line >500 chars avg | `EXCLUDED (minified_or_bundle)` | Prevents wasting entire token windows on webpack output. |
| **Vendored dependencies** | `vendor/**`, `node_modules/**`, `third_party/**` | `EXCLUDED (vendored)` for LLM; still eligible for secret/SCA scan if configured. | Configurable allowlist override. |
| **Binary files** | Images, PDFs, archives, executables, git binary patches | `EXCLUDED (binary)` | Never fed to text parser or LLM. |
| **Large data / snapshots** | `*.snap`, `*.svg` >50 KB, CSV/JSON fixtures >200 KB | `EXCLUDED (oversized_data_asset)` | Logged with exact byte size. |
| **Secret-bearing config** | `.env*`, `*.pem`, `*.key` | `EXCLUDED (sensitive_file_policy)` from LLM egress; **STILL SCANNED locally by Gitleaks** | Never send suspected secret files to external LLM endpoints! |

## 3. Retry, Timeout, Partial-Failure & Resource-Limit Policy

| Control | Default (Conservative for 15.7 GB CPU Dev Host — Tunable) | Behavior on Exceed |
|---|---|---|
| Per-file parse timeout | `2 s` | Fall back to text-hunk mode or mark `FAILED (parse_timeout)` |
| Per-file max size (LLM context) | `256 KB` (source AST cap `1 MB`) | Switch to hunk-only window or `EXCLUDED (file_too_large)` |
| Batch prompt budget | Model-dependent; e.g., `6,000` input tokens on 8k local Ollama, `24,000` on 32k+ | Sub-split batch by AST unit; never silently drop hunks |
| Per-batch LLM timeout | `120 s` (configurable higher for slow CPU inference) | Retry up to 3× (backoff 2s, 5s, 12s + jitter); then mark batch files `FAILED (provider_timeout)` |
| Circuit breaker | `5` consecutive transient/provider failures | Halt further LLM calls, keep scanner findings, mark remaining files `PENDING`, emit `partial: true` report + `--resume` command |
| Max run wall-clock time | `1,800 s` (30 min CLI default; configurable) | Flush checkpoint, finish steps 13–18 on completed batches, emit `partial: true` report |
| Max worker memory (server P1) | `2 GB` container limit (tunable) | Process files sequentially/streaming; abort oversized single task cleanly without taking down worker pool |
| Scanner subprocess timeout | `180 s` per scanner | Mark scanner status `DEGRADED (timeout)` in report; never silently assume "0 vulnerabilities" |
| Unsupported languages | Any extension outside Py/TS/JS (P0) | Run regex/text hunk review (`parse_mode=text_fallback`) + generic secret/SCA scanners; report language in metadata |

## 4. Duplicate & False-Positive Control Summary
- **Cross-batch overlap dedup:** Overlap lines carry original canonical line numbers; identical `(file, line±3, category, normalized_title_tokens)` collapse.
- **Scanner-AI fusion:** If AI comments on the same line/CWE already caught by Gitleaks/Opengrep, merge into one finding keeping `CONFIRMED_SCANNER` provenance and attaching AI's contextual explanation/fix as `ai_enrichment`.
- **Anti-hallucination gate:** Any AI finding failing path, line-range, or snippet check is quarantined to `rejected_findings[]` with reason (`missing_file`, `line_out_of_bounds`, `snippet_mismatch`, `malformed_schema`).
- **Confidence honesty:** Output uses categorical `confidence_label` (`low` | `medium` | `high`) + `confidence_basis` (`deterministic_rule` | `llm_heuristic_uncalibrated`), **never** fake calibrated percentages like `0.94`.
