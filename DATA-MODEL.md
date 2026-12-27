# Data Model — PR Sentinel

> **Owner:** `software-engineering` (simulated sequentially by HERO)
> **Stage:** `S — SETUP` | **Task:** `PR-011`, `PR-012` | **Last updated:** `2026-12-27`
>
> **Storage strategy:** P0 uses **SQLite (WAL mode)** for zero-setup local checkpoints and resumability. P1 adds **PostgreSQL** via a repository/store interface (`CheckpointStore`) using identical logical entities. No MongoDB required (avoids Kodus's dual-DB ops burden — `RS-005`).

## 1. Entity Relationship Overview

```mermaid
erDiagram
  REVIEW_RUN ||--o{ FILE_STATUS : tracks
  REVIEW_RUN ||--o{ REVIEW_BATCH : schedules
  REVIEW_RUN ||--o{ FINDING : produces
  REVIEW_RUN ||--o{ REJECTED_FINDING : quarantines
  REVIEW_RUN ||--o{ SCANNER_EXECUTION : runs
  REVIEW_RUN ||--o{ PUBLISHED_COMMENT : posts
  REVIEW_BATCH }o--o{ FILE_STATUS : covers
  FINDING ||--o{ FINDING_FEEDBACK : receives
```

## 2. Core Entities

### `review_runs`
| Field | Type | Notes |
|---|---|---|
| `run_id` | TEXT (UUIDv7/ULID) PK | Unique execution identifier |
| `idempotency_key` | TEXT UNIQUE | Hash of `(provider, repo, pr_number, head_sha, config_hash)` |
| `provider` | TEXT | `local` \| `github` \| `gitlab` \| `bitbucket` |
| `repo_ref` | TEXT | `owner/repo` or sanitized local label (no secrets) |
| `pr_number` | INTEGER NULL | Null for local git range |
| `base_sha` / `head_sha` | TEXT | Pinned commit SHAs (never mutable branch names alone) |
| `diff_sha256` | TEXT | Normalized diff digest |
| `status` | TEXT | `PENDING` \| `RUNNING` \| `COMPLETED` \| `PARTIAL` \| `FAILED` \| `CANCELLED` |
| `model_provider` / `model_name` | TEXT | e.g., `ollama` / `<model-tag>` or `mock` |
| `total_files` | INTEGER | Exact count of changed files enumerated |
| `total_lines_changed` | INTEGER | Additions + deletions |
| `tokens_in` / `tokens_out` | INTEGER | Actual reported (or flagged `estimated=true`) |
| `partial` | BOOLEAN | `true` if any file is `FAILED` or `PENDING` |
| `started_at` / `finished_at` | TEXT (ISO-8601 UTC) | Null until started/finished |
| `expires_at` | TEXT (ISO-8601 UTC) | Retention deadline (auto-purge support) |

### `file_statuses` (The Completeness Ledger)
| Field | Type | Notes |
|---|---|---|
| `run_id` | TEXT FK | References `review_runs.run_id` (composite PK with `file_path`) |
| `file_path` | TEXT | Canonical POSIX-relative normalized path (no `..`, no leading `/`) |
| `old_path` | TEXT NULL | For renames/copies |
| `change_type` | TEXT | `added` \| `modified` \| `deleted` \| `renamed` \| `copied` \| `binary` |
| `classification` | TEXT | `source` \| `test` \| `config` \| `docs` \| `lockfile` \| `generated` \| `vendored` \| `binary` \| `sensitive` \| `unknown` |
| `parse_mode` | TEXT | `tree_sitter` \| `text_fallback` \| `skipped` |
| `status` | TEXT | **`REVIEWED` \| `EXCLUDED` \| `FAILED` \| `PENDING`** |
| `reason_code` | TEXT NULL | Required whenever `status` is `EXCLUDED` or `FAILED` |
| `reason_detail` | TEXT NULL | Human-readable explanation / matched rule (redacted) |
| `lines_added` / `lines_deleted` | INTEGER | Per-file diff stats |
| `llm_eligible` | BOOLEAN | `false` for binaries, lockfiles, sensitive files, generated code |
| `scanner_status` | TEXT | `SCANNED` \| `SKIPPED` \| `FAILED` \| `NOT_APPLICABLE` |
| `batch_ids_json` | TEXT | JSON array of covering `batch_id`s |
| `updated_at` | TEXT | ISO-8601 UTC |

### `review_batches`
| Field | Type | Notes |
|---|---|---|
| `batch_id` | TEXT PK | Deterministic ID within run |
| `run_id` | TEXT FK | |
| `group_id` | TEXT | Logical dependency cluster ID |
| `batch_kind` | TEXT | `individual` \| `cross_file` |
| `input_hash` | TEXT | Hash of prompt template + diff/context payload (for resume safety) |
| `token_estimate` | INTEGER | Pre-flight token count |
| `tokens_in` / `tokens_out` | INTEGER | Measured or estimated |
| `status` | TEXT | `PENDING` \| `RUNNING` \| `SUCCEEDED` \| `FAILED` \| `SKIPPED` |
| `attempts` | INTEGER | Bounded retry counter (max 3) |
| `latency_ms` | INTEGER NULL | Provider call duration |
| `error_code` / `error_detail` | TEXT NULL | Redacted error info |

### `findings` (Canonical Finding Schema)
| Field | Type | Notes |
|---|---|---|
| `finding_id` | TEXT PK | Deterministic fingerprint hash for dedup/idempotency |
| `run_id` | TEXT FK | |
| `file_path` | TEXT | Canonical POSIX path |
| `line_start` / `line_end` | INTEGER | 1-indexed inclusive (`line_end >= line_start`) |
| `scope` | TEXT | `changed_line` \| `context_line` \| `cross_file` |
| `related_locations_json` | TEXT | Optional JSON list of secondary `(file_path, line_start, line_end, role)` |
| `title` | TEXT | Concise action-oriented title (<= 120 chars) |
| `explanation` | TEXT | Plain-language explanation |
| `evidence_snippet` | TEXT | **Verified, secret-redacted** code snippet |
| `why_problematic` | TEXT | Failure scenario / impact |
| `severity` | TEXT | `critical` \| `high` \| `medium` \| `low` \| `info` |
| `confidence_label` | TEXT | `high` \| `medium` \| `low` (categorical, NOT a calibrated probability) |
| `confidence_basis` | TEXT | `deterministic_rule` \| `llm_heuristic_uncalibrated` \| `hybrid_corroborated` |
| `category` | TEXT | `runtime_bug` \| `logic_error` \| `type_null` \| `race_condition` \| `resource_memory` \| `performance` \| `error_handling` \| `api_misuse` \| `regression` \| `cross_file` \| `maintainability` \| `security` \| `secret` \| `dependency` |
| `provenance` | TEXT | **`CONFIRMED_SCANNER` \| `AI_HYPOTHESIS` \| `NEEDS_VERIFICATION`** |
| `source_tools_json` | TEXT | e.g., `["gitleaks"]`, `["opengrep", "ollama:model"]` |
| `rule_id` / `cwe_id` | TEXT NULL | Standard rule/CWE identifier where applicable |
| `suggested_fix` | TEXT NULL | Optional minimal patch/recommendation (redacted) |
| `merged_count` | INTEGER | Number of raw duplicates collapsed into this finding |
| `evidence_verified` | BOOLEAN | Must be `true` for published AI findings |

### `rejected_findings` (Audit Trail — Never Published as Verified)
- `rejection_id`, `run_id`, `batch_id`, `raw_file_path`, `raw_line_start`, `rejection_reason` (`missing_file` | `line_out_of_bounds` | `snippet_mismatch` | `schema_invalid` | `prompt_injection_filtered`), `created_at`.

### `scanner_executions`
- `exec_id`, `run_id`, `tool_name` (`gitleaks` | `osv-scanner` | `opengrep` | `trivy`), `tool_version`, `ruleset_ref`, `status` (`OK` | `DEGRADED` | `FAILED` | `NOT_INSTALLED`), `duration_ms`, `findings_count`, `error_summary`.

### `published_comments` & `finding_feedback` (P1 triage)
- `published_comments`: `run_id`, `provider`, `remote_comment_id`, `comment_kind` (`summary` | `inline`), `idempotency_marker`, `published_at`.
- `finding_feedback` (P1): `finding_id`, `verdict` (`valid` | `false_positive` | `wont_fix` | `duplicate`), `reviewer_role`, `note`, `created_at`.

## 3. Data Retention & Deletion Policy
- **Local CLI (P0):** SQLite DB stored under user-controlled `.pr-sentinel/` (gitignored). Users delete runs via `pr-sentinel db purge --older-than 30d` or delete the file.
- **No raw source retention by default:** Store only minimal redacted `evidence_snippet` lines (max ~20 lines per finding), NOT full repository mirrors, once a run completes (configurable temp clone auto-cleanup via `finally` block).
- **Server mode (P1):** Configurable TTL (`expires_at`, default 30 days) with scheduled purge job + explicit `DELETE /api/v1/runs/{run_id}` endpoint.
