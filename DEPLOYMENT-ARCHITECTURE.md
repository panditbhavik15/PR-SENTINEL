# Deployment Architecture — PR Sentinel

> **Owner:** `automation-devops` (simulated sequentially by HERO)
> **Stage:** `S — SETUP` | **Task:** `PR-011`, `PR-015` | **Last updated:** `2026-12-27`
>
> **No infrastructure provisioned yet:** This document defines target topologies only. Zero cloud resources, containers, or paid services have been created.

## 1. Mode A — Local Developer CLI (P0, ₹0, Zero Egress)

```mermaid
flowchart LR
  DEV["Developer Host<br/>(Linux / macOS / Windows)"] --> CLI["pr-sentinel CLI<br/>(Python venv / pipx)"]
  CLI --> GIT["Local Git Repo<br/>(read-only access)"]
  CLI --> DB["SQLite WAL<br/>.pr-sentinel/state.db"]
  CLI --> SCAN["Local Scanners<br/>Gitleaks / OSV / Opengrep"]
  CLI --> OL["Local Ollama<br/>127.0.0.1:11434"]
  CLI --> OUT["Markdown / JSON / SARIF"]
```
- **Network egress:** **None** when using `--offline --model-provider ollama` (only local `127.0.0.1` loopback).
- **Secrets:** Zero required for local git review.
- **State cleanup:** Temp workspaces purged on exit; `pr-sentinel db purge` removes historical metadata.

## 2. Mode B — CI Runner Mode (P0, GitHub Actions / GitLab CI / Bitbucket Pipelines)

- Runs inside an ephemeral CI runner (`ubuntu-latest` — unlimited free minutes for public GitHub repos per `RS-020`).
- Permissions: `contents: read`, `pull-requests: write` (only when `--publish`), `security-events: write` (only when uploading SARIF).
- **Fork-PR safety:** On GitHub, use `pull_request` (NOT `pull_request_target`!) when processing untrusted fork code; keep `--dry-run` / artifact upload for untrusted forks unless explicitly gated with read-only permissions and zero secrets exposed.
- Checkpoints persisted via CI cache/artifact for `--resume` across timed-out jobs.

## 3. Mode C — Self-Hosted Team Stack (P1, Docker Compose)

```mermaid
flowchart LR
  GITP["GitHub / GitLab / Bitbucket"] -->|HTTPS Webhook| RP["Reverse Proxy (TLS)<br/>Caddy / Nginx"]
  RP --> API["pr-sentinel-api<br/>(FastAPI, non-root)"]
  API --> PG["PostgreSQL<br/>(state + job queue)"]
  API -.optional.-> RD["Redis<br/>(rate limit / queue)"]
  WK["pr-sentinel-worker<br/>(isolated non-root, mem/CPU cap)"] --> PG
  WK --> SB["Ephemeral Scan Sandbox<br/>(no network, read-only repo mount)"]
  WK --> LLM["Internal Ollama / vLLM<br/>(private VPC network)"]
  UI["Static Web SPA (P1)<br/>served via Proxy/API"] --> API
```

### Security Isolation Rules for Self-Hosted Mode
- **Separate trust zones:** Webhook API never parses untrusted repo diffs or invokes scanners directly — it validates signatures, writes a job row, and returns `202`.
- **Network segmentation:** Scan sandbox runs with `--network=none` (OSV-Scanner uses offline DB snapshot updated separately!). Worker has egress allowlist limited to configured Git host + configured LLM endpoint.
- **Container hardening:** Non-root UID, `read_only: true` root filesystem, `cap_drop: [ALL]`, `no-new-privileges: true`, tmpfs workspace wiped per run, explicit CPU/memory/PID limits.
- **Secrets management:** Docker secrets / mounted read-only secret files or KMS/Vault in enterprise setups — never bake tokens into images or print in logs.
- **Backup & Recovery:** Daily `pg_dump` encrypted backup with tested restore drill before production (Stage A/L). Checkpoints allow re-running interrupted jobs idempotently.

## 4. Mode D — Air-Gapped / Restricted VPC (P1/P2)
- Pre-mirror container images, Python wheels, Tree-sitter grammar wheels, Gitleaks binary, OSV offline vulnerability bundle, and Opengrep/custom ruleset onto internal registry.
- Point `ModelProvider` to internal vLLM/Ollama GPU host. Zero public internet routes required at runtime.

## 5. Rollback Strategy
- CLI/Action: pin immutable release tag/commit SHA; roll back by reverting workflow pin.
- Server (P1): blue/green or tagged Docker Compose rollback + backward-compatible DB migrations (expand-contract).

## 6. Phase 3 — Automated CD and AI Review Integration

`.github/workflows/cd.yml` implements tag-driven release packaging (Python wheel/sdist, web dashboard, GHCR image, GitHub release) and optional staging/production deployment through configurable webhooks. `staging` and `production` are GitHub Environments; production should require reviewer approval in repository settings. Deploy jobs skip with a clear message when enable variables are absent, so no credentials or external platform are invented.

`.github/workflows/ai-review.yml` runs PR-SENTINEL from the trusted base revision on `pull_request` events, uses minimal permissions, gives fork PRs no secrets or write access, and publishes a separate `pr-sentinel/ai-review` status and PR comment only for same-repository PRs. See `CI-CD-ARCHITECTURE.md` for the workflow diagram, variable list, quality gate, and rollback steps.
