# CI/CD Architecture — PR Sentinel (Phase 3)

PR Sentinel uses GitHub Actions because the repository is hosted on GitHub and no other CI platform existed before Phase 3. Three pinned workflows implement checks, release delivery, and AI PR review.

## 1. Language selection

| Part | Language | Reason |
|---|---|---|
| Review engine, agents, routing, cache, CLI, API server | Python 3.11+ | Existing typed codebase and Tree-sitter integrations; no rewrite needed. |
| Dashboard | TypeScript + React + Vite | Existing typed SPA with `tsc` build checks. |
| CI/CD and automation | GitHub Actions YAML | Native to the hosting platform; no extra runtime or service to maintain. |

No Go, Rust, or Java service was added. The measured bottleneck in local tests was provider latency and repeated model calls, not Python parsing or API overhead. Adding another language would add build, deployment, and security surface without a measured gain. Python and Node are the only runtimes installed in CI.

## 2. Workflow map

```mermaid
flowchart LR
    PR[Pull request / push / manual] --> CI[ci.yml]
    CI --> PY[Python 3.11 + 3.12: ruff, mypy, pytest+coverage, config validation]
    CI --> WEB[Node 20: npm ci, tsc + Vite build]
    CI --> AUDIT[pip-audit + npm audit]
    CI --> SEC[gitleaks secret scan]
    CI --> CQL[CodeQL: Python + TypeScript]
    CI --> ZIZ[zizmor workflow scan]
    CI --> DOCKER[docker build validation]

    PR --> AIR[ai-review.yml: pull_request only, trusted base checkout]
    AIR --> CLI[pr-sentinel review --provider github]
    CLI --> SAME{Same-repo PR?}
    SAME -->|yes| COMMENT[Post/update PR comment]
    SAME -->|yes| STATUS[Post pr-sentinel/ai-review commit status]
    SAME -->|no: fork| ARTIFACT[Report artifact only; no secrets or writes]
    COMMENT --> REPORT[Upload report artifact]
    STATUS --> REPORT

    TAG[Tag v* or manual dispatch] --> CD[cd.yml]
    CD --> BUILD[Wheel + web dist artifacts, GHCR image, GitHub release]
    BUILD --> STG[staging environment deploy via optional webhook + health check]
    STG --> PROD[production environment with required reviewer + optional webhook + health check]
```

## 3. CI checks (`ci.yml`)

Triggers: pull requests, pushes to `main`, `develop`, and `feat/**`, and `workflow_dispatch`. Permissions are read-only by default (`contents: read`); only CodeQL adds `security-events: write` in its job.

- **Python matrix:** 3.11 and 3.12. Installs `.[ast,server,dev]`; runs `ruff check src tests benchmarks`, `mypy`, `coverage run -m pytest -q`, `coverage report` (fails under 70%), config validation, and `pr-sentinel doctor --model-provider mock --json`.
- **Web:** Node 20 with npm cache; `npm ci`; `npm run build` (TypeScript type check plus Vite production build).
- **Dependency audit:** `pip-audit --desc` and `npm audit --audit-level=high --omit=dev`.
- **Secret scan:** gitleaks action on full history.
- **Code security:** CodeQL for Python and JavaScript/TypeScript.
- **Workflow security:** zizmor action.
- **Docker build validation:** `docker build -t pr-sentinel:ci .` (not run locally because Docker is not installed on this host).

Actions are pinned to full commit SHAs. Workflow YAML is parsed and checked by `tests/unit/test_phase3_platform.py`.

### Quality gate rules

CI fails if lint, type check, tests, coverage, web build, dependency audit, secret scan, CodeQL, zizmor, or Docker build fails. The AI review status is separate (`pr-sentinel/ai-review`) and never overrides a failed CI test workflow. To enforce required checks, configure branch protection or repository rulesets on `main` to require the CI workflow jobs and `pr-sentinel/ai-review`; this repository file cannot verify or enable branch protection. No branch protection change was made by this phase.

## 4. AI review workflow (`ai-review.yml`)

- Trigger: `pull_request` (`opened`, `synchronize`, `reopened`, `ready_for_review`); never `pull_request_target`.
- Checks out the **trusted base revision** (`github.event.pull_request.base.sha`) with `persist-credentials: false`, then installs PR-SENTINEL from that base code. It never executes code from the PR head.
- Permissions: `contents: read`, `pull-requests: write`, `statuses: write` at the job level; top-level is `contents: read`.
- Runs `pr-sentinel review --provider github --repo <owner/repo> --pr <number>` in Markdown format and uploads the report artifact.
- Same-repository PRs also run with `--publish --publish-status`: update one marker comment and post the `pr-sentinel/ai-review` commit status.
- Fork PRs never receive repository secrets (explicit conditional secret expressions resolve to empty), run in mock/offline mode, and skip publishing. The report is available as a workflow artifact only.
- Loop prevention: only `pull_request` activity triggers the workflow, not comments or commit statuses. Re-runs update the same marker comment and commit status.
- Model configuration is repo-variable driven (`PR_SENTINEL_MODEL_PROVIDER`, `PR_SENTINEL_MODEL_NAME`, `PR_SENTINEL_OFFLINE`, router routes, optional `PR_SENTINEL_OPENAI_COMPAT_BASE_URL`) plus repository secrets (`PR_SENTINEL_OPENAI_COMPAT_API_KEY`, `PR_SENTINEL_ANTHROPIC_API_KEY`, `PR_SENTINEL_GEMINI_API_KEY`). With no variables, it uses the offline mock provider.

### AI review status policy

`src/pr_sentinel/ci/status.py` maps a review to context `pr-sentinel/ai-review`:

- If a known CI conclusion is failed, cancelled, timed out, or action-required: state `failure` (never pass).
- If a known CI conclusion is pending: state `pending` (never pass).
- Critical findings block when `block_on_critical=true`; high findings block when `block_on_high=true` (default); medium blocks only when `block_on_medium=true`; `FALSE_POSITIVE` findings never block.
- Failed/partial runs block when `block_on_partial=true`; cancelled runs never pass.
- Otherwise the AI review reports `success` with its own context, separate from the CI test workflow.

CLI: `--ci-conclusion success|failure|cancelled|timed_out|pending|skipped` is optional; omit it to report the AI review result only.

## 5. CD workflow (`cd.yml`)

Triggers: successful `CI` workflow runs on `main` (`workflow_run` with conclusion `success`), version tags `v*`, and `workflow_dispatch`. CI-triggered runs build and deploy the tested main commit to staging; tag builds additionally create a GitHub release. It builds the Python wheel/sdist and web dashboard, uploads release artifacts, builds and pushes a container image to GHCR using the built-in `GITHUB_TOKEN`.

Deployment is configurable and does not invent credentials:

- `staging` environment job: set repository variable `ENABLE_STAGING_DEPLOY=true`, variable `STAGING_URL`, and secret `STAGING_DEPLOY_WEBHOOK`; the workflow POSTs image metadata to the webhook, then polls `STAGING_URL/api/v1/health`.
- `production` environment job: configure the GitHub `production` environment with required reviewers, set `ENABLE_PRODUCTION_DEPLOY=true`, `PRODUCTION_URL`, and `PRODUCTION_DEPLOY_WEBHOOK`; deployment waits for environment approval, posts to the webhook, and polls the health endpoint.
- If the enable variables are not set, deploy jobs only print a clear skip message. No external deployment runs and no fake success is reported.

Rollback: re-run `cd.yml` with `workflow_dispatch` and the previous `image_tag`, or deploy the previous immutable `ghcr.io/<owner>/<repo>:sha-<commit>` tag. Environment-specific config lives in GitHub environments and repository variables/secrets. See `DEPLOYMENT-ARCHITECTURE.md` for topology options.

## 6. Environment variables and secrets

All model and Git credentials use environment variables or GitHub secrets; none are committed. Full local template: `.env.example`; YAML example: `config.example.yml`.

| Area | Variables |
|---|---|
| Provider | `PR_SENTINEL_MODEL_PROVIDER`, `PR_SENTINEL_MODEL_NAME`, `PR_SENTINEL_OLLAMA_BASE_URL`, `PR_SENTINEL_OPENAI_COMPAT_BASE_URL`, `PR_SENTINEL_OPENAI_COMPAT_API_KEY`, `PR_SENTINEL_ANTHROPIC_BASE_URL`, `PR_SENTINEL_ANTHROPIC_API_KEY`, `PR_SENTINEL_GEMINI_BASE_URL`, `PR_SENTINEL_GEMINI_API_KEY` |
| Routing | `PR_SENTINEL_ROUTER_FAST`, `PR_SENTINEL_ROUTER_STANDARD`, `PR_SENTINEL_ROUTER_DEEP`, `PR_SENTINEL_ROUTER_SECURITY`, `PR_SENTINEL_ROUTER_FALLBACKS` (`provider:model`), `PR_SENTINEL_ROUTER_RETRY_ATTEMPTS`, `PR_SENTINEL_ROUTER_BACKOFF_BASE_S`, `PR_SENTINEL_ROUTER_BACKOFF_MAX_S` |
| Performance | `PR_SENTINEL_CACHE_ENABLED`, `PR_SENTINEL_CACHE_TTL_DAYS`, `PR_SENTINEL_PARSE_CACHE_ENABLED`, `PR_SENTINEL_PARSE_CACHE_MAX_ENTRIES`, `PR_SENTINEL_MAX_CONCURRENT_JOBS` |
| CI policy | `PR_SENTINEL_CI_BLOCK_ON_CRITICAL`, `PR_SENTINEL_CI_BLOCK_ON_HIGH`, `PR_SENTINEL_CI_BLOCK_ON_MEDIUM`, `PR_SENTINEL_CI_BLOCK_ON_PARTIAL` |
| GitHub / CD | `PR_SENTINEL_GITHUB_TOKEN`, `PR_SENTINEL_GITHUB_API_URL`, repository variables above, and environment webhook secrets |

## 7. Local development and troubleshooting

```bash
python -m venv .venv
. .venv/bin/activate            # Windows: .venv\Scripts\activate
pip install -e ".[ast,server,dev]"
cd web && npm ci && cd ..
bash scripts/check.sh           # Windows: powershell -File scripts/check.ps1
```

Troubleshooting:

- **`mypy` DLL blocked on Windows:** use the pure-Python mypy wheel (`pip install mypy==2.4.1`) or run CI on Linux.
- **`offline` blocks a provider:** set `PR_SENTINEL_OFFLINE=false` intentionally, or use `mock`/loopback `ollama`.
- **Router config error:** each route must be `provider:model`; fallback entries are comma-separated `provider:model`.
- **Cache does not hit:** cache requires `PR_SENTINEL_CACHE_ENABLED=true`, a checkpoint store, a completed non-partial run, and identical diff, model/routing, policy, scanners, workspace, and review-affecting memory. Use `--resume` or scanners-only mode to bypass cache intentionally.
- **AI review status failed when CI was failing:** this is intended; the AI gate never marks a failed or pending CI run as passing.
- **Workflow publish skipped on a fork PR:** fork PRs do not receive secrets or write tokens; this is intended.
- **Docker not installed locally:** Docker build validation runs in CI only; `docker compose config` can validate compose syntax on hosts with Docker.
