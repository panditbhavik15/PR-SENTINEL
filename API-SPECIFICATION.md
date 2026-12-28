# API Specification — PR Sentinel

> **Owner:** `software-engineering` (simulated sequentially by HERO)
> **Stage:** `S — SETUP` | **Task:** `PR-013`, `PR-014` | **Last updated:** `2026-12-27`
>
> **Status:** Design contract with a working local MVP implementation in `src/pr_sentinel/server/app.py` and `src/pr_sentinel/cli/main.py`. Webhook routes currently verify signatures and deduplicate deliveries but do not enqueue review jobs yet.

## 1. Core Python Contracts (P0 — Provider-Independent)

### 1.1 `GitProviderAdapter` Protocol
Every Git platform (local, GitHub, GitLab, Bitbucket) implements the same interface so `core/` never imports vendor SDKs:

```python
class GitProviderAdapter(Protocol):
    name: str  # "local" | "github" | "gitlab" | "bitbucket"

    def fetch_change_metadata(self, target: ReviewTarget) -> ChangeMetadata: ...
    def list_changed_files(self, target: ReviewTarget) -> list[ChangedFileEntry]: ...
    def fetch_diff(self, target: ReviewTarget, files: list[ChangedFileEntry]) -> NormalizedDiff: ...
    def supports_clone_fallback(self) -> bool: ...
    def materialize_commits(self, target: ReviewTarget, dest_dir: Path) -> MaterializedRefs: ...
    def publish_review(self, target: ReviewTarget, report: ReviewReport, *, dry_run: bool = True) -> PublishResult: ...
```

**Contract guarantees:**
- `list_changed_files` handles pagination completely and raises explicit `ProviderLimitError` (never silently truncates!) when upstream caps hit.
- `publish_review` defaults to `dry_run=True`, enforces idempotent markers, redacts secrets, and never approves/merges PRs.

### 1.2 `ModelProvider` Protocol
```python
class ModelProvider(Protocol):
    provider_id: str        # "mock" | "ollama" | "openai_compat"
    model_name: str
    max_context_tokens: int

    def count_tokens(self, text: str) -> TokenCount: ...  # exact or marked estimated=True
    def generate_structured(
        self,
        *,
        system_prompt: str,
        user_payload: str,
        json_schema: dict[str, Any],
        timeout_s: float,
    ) -> StructuredModelResponse: ...
    def healthcheck(self) -> ProviderHealth: ...
```

**Contract guarantees:**
- Returns `StructuredModelResponse(raw_text, parsed_json, tokens_in, tokens_out, latency_ms, finish_reason)`.
- Never reads environment variables inside `core/` — config injects credentials into adapters only.
- Must expose `is_external_egress: bool` so offline-privacy checks fail closed when a user requests `--offline` with a non-local endpoint!

### 1.3 `SecurityScannerAdapter` Protocol
```python
class SecurityScannerAdapter(Protocol):
    tool_name: str  # "gitleaks" | "osv-scanner" | "opengrep" | "trivy"
    def detect(self) -> ScannerInfo: ...  # version, path, installed bool
    def scan(self, workspace: Path, target_files: list[str], *, timeout_s: float) -> ScannerRunResult: ...
```

## 2. CLI Specification (P0)

| Command | Purpose | Key Flags |
|---|---|---|
| `pr-sentinel review` | Run the 18-step review pipeline | `--provider local\|github`, `--repo`, `--pr`, `--base`, `--head`, `--model-provider mock\|ollama\|openai_compat`, `--model`, `--config .pr-sentinel.yml`, `--format markdown\|json\|sarif`, `--out`, `--scanners-only`, `--offline`, `--resume <run_id>`, `--dry-run` (default), `--publish` (explicit opt-in) |
| `pr-sentinel status <run_id>` | Inspect completeness ledger & partial status | `--json` |
| `pr-sentinel explain-exclusions <run_id>` | Show every excluded/failed file and matched rule | `--json` |
| `pr-sentinel export <run_id>` | Re-export stored run to Markdown / JSON / SARIF 2.1.0 | `--format`, `--out` |
| `pr-sentinel db purge` | Delete old local review records (privacy/retention) | `--older-than <days>`, `--run-id`, `--yes` |
| `pr-sentinel doctor` | Check Python, Tree-sitter grammars, Ollama, Gitleaks, OSV-Scanner, Opengrep | `--json` |
| `pr-sentinel bench` | Execute reproducible benchmark dataset & write metrics JSON/MD | `--dataset`, `--model-provider`, `--model`, `--out` |

**Standard CLI exit codes:**
- `0` — Run completed (`PARTIAL` only if `--allow-partial` passed; otherwise `2`).
- `1` — Configuration / authentication / internal error.
- `2` — Partial completion (`PENDING`/`FAILED` files exist) — safe to inspect & `--resume`.
- `3` — Policy threshold violated (optional CI gate, e.g., `--fail-on critical` / `CONFIRMED_SCANNER`).

## 3. REST & Webhook API Specification (P1 — FastAPI Self-Hosted Server)

Base prefix: `/api/v1` (OpenAPI generated automatically by FastAPI in Stage C/P1).

| Method | Path | Auth | Purpose |
|---|---|---|---|
| `GET` | `/api/v1/health` | None | Liveness probe (no sensitive config exposed) |
| `GET` | `/api/v1/ready` | Internal | DB, queue, and scanner readiness check |
| `POST` | `/api/v1/webhooks/github` | HMAC `X-Hub-Signature-256` | Validate delivery, dedup by `X-GitHub-Delivery`, enqueue review job (`202`) |
| `POST` | `/api/v1/webhooks/gitlab` | `X-Gitlab-Token` (constant-time eq) | Validate MR event & enqueue (`202`) |
| `POST` | `/api/v1/webhooks/bitbucket` | HMAC `X-Hub-Signature` | Validate PR event & enqueue (`202`) |
| `POST` | `/api/v1/runs` | Bearer / API token (RBAC) | Manually trigger a review run (`202 Accepted`) |
| `GET` | `/api/v1/runs` | Bearer / API token | Paginated list of runs with status/repo filters |
| `GET` | `/api/v1/runs/{run_id}` | Bearer / API token | Run summary + completeness ledger counts |
| `GET` | `/api/v1/runs/{run_id}/files` | Bearer / API token | Filterable per-file status ledger (`?status=FAILED`) |
| `GET` | `/api/v1/runs/{run_id}/findings` | Bearer / API token | Filterable findings (`?severity=high&provenance=CONFIRMED_SCANNER`) |
| `GET` | `/api/v1/runs/{run_id}/export?format=sarif` | Bearer / API token | Export JSON / Markdown / SARIF 2.1.0 |
| `POST` | `/api/v1/runs/{run_id}/resume` | Operator token | Resume `PARTIAL` / `FAILED` run |
| `POST` | `/api/v1/findings/{finding_id}/feedback` | Reviewer token | Record `valid` / `false_positive` / `wont_fix` / `duplicate` |
| `DELETE` | `/api/v1/runs/{run_id}` | Admin token | Delete run data & stored snippets (retention/erasure) |

## 4. Standardized Error Format
```json
{
  "error": {
    "code": "PROVIDER_LIMIT_EXCEEDED",
    "message": "GitHub unified diff exceeded file limit; enable clone fallback or use local mode.",
    "request_id": "01J...",
    "retryable": false
  }
}
```
Never include stack traces, filesystem paths, webhook secrets, or bearer tokens in API error payloads.

## Phase 2 Autonomous Review Endpoints (Implemented)

All routes below require the same bearer-token/loopback auth as other protected routes.

| Method | Path | Behavior |
|---|---|---|
| `POST` | `/api/v1/jobs` | Start an asynchronous local review. Returns `202` with `job_id`, `status`, `stage`, `percent`, `detail`, `run_id`, `error`. |
| `GET` | `/api/v1/jobs/{job_id}` | Return current job state and progress percent. |
| `POST` | `/api/v1/jobs/{job_id}/cancel` | Request cooperative cancellation. Returns `CANCELLING` or current state. |
| `GET` | `/api/v1/runs/{run_id}/intelligence` | Return `risk_score`, `severity_distribution`, `agent_runs`, `investigations`, `fix_proposals`, `regression_analysis`, `memory_applied`, and usage/cost metrics. |
| `POST` | `/api/v1/runs/{run_id}/fixes/{proposal_id}/apply` | Apply a validated fix. Body requires `approved: true`, `approved_by`, and `workspace_path`. Missing approval returns `403 APPROVAL_REQUIRED`. The server re-checks file paths, baseline hash, and allowed status. Never pushes or merges. |
| `GET` | `/api/v1/memory?repo_key=...&kind=...` | List non-expired, redacted memory for exactly one repository key (`provider:repo_ref`). |
| `DELETE` | `/api/v1/memory?repo_key=...&memory_id=...` | Delete one memory record inside the repo namespace, or all memory for the repo when `memory_id` is omitted. |
| `POST` | `/api/v1/memory/conventions` | Store repository coding conventions (`repo_key`, `conventions`, 1..4000 chars). |

Findings now include `agent`, `agents`, `agent_opinions`, `status` (`CONFIRMED|LIKELY|NEEDS_VALIDATION|FALSE_POSITIVE`), `confidence_score`, `root_cause`, `impact`, `validation_method`, `related_tests`, and `consensus_note`. Run results include `risk_score`, `severity_distribution`, `agent_runs` (with timelines), `investigations`, `fix_proposals` (API responses omit full `new_content`), `regression_analysis`, and `memory_applied`. Existing routes and fields remain backward compatible.
