# Self-Hosting & Zero-Budget Development Plan — PR Sentinel

> **Owner:** `automation-devops` & `hero-orchestrator` (simulated sequentially by HERO)
> **Stage:** `S — SETUP` | **Task:** `PR-018` / Workstream 8 | **Last updated:** `2026-12-27`
>
> **Budget rule:** **₹0 additional infrastructure expenditure** for initial Setup and Creation. No paid APIs, cloud VMs, GPUs, or SaaS subscriptions may be activated without explicit owner approval.

## 1. Zero-Budget Development Stack (Stage S → Stage C)

| Need | Zero-Cost Solution | Notes / Limits |
|---|---|---|
| Local dev machine | Existing host (`RS-023`): Intel Core i5-13420H (8C/12T), `15.7 GB` RAM, Intel UHD integrated GPU, `~100 GB` free on `E:` | Plenty of disk & CPU for engine dev, Tree-sitter, scanners, SQLite, mock tests; **CPU-only LLM inference constraint** (3B–7B quantized only!) |
| Languages & runtimes | Python (`3.14.3` installed — verify `tree-sitter` wheels or add Python `3.12` free), Node `v24.14.1` (for P1 UI only), Git `2.53.0` | ₹0 |
| Local AI inference | **Ollama** (MIT — not yet installed) + small open-weight 3B–7B `Q4_K_M` model (~2–5 GB disk/RAM) | Check each model's license card before redistribution (`RS-015`). Use deterministic `mock` provider for 99% of automated CI/unit tests! |
| Deterministic security scanners | **Gitleaks** (MIT), **OSV-Scanner** (Apache-2.0), **Opengrep** (LGPL-2.1) — free local binaries | Currently **not installed** on dev host (`RS-023`); install in Stage C M3 (keep tests mock-capable when absent) |
| Database & checkpoints | **SQLite WAL** (Python stdlib, ₹0, zero daemon) | No paid Postgres/Redis needed in P0 |
| Source control & CI | GitHub Free + **GitHub Actions** (`RS-020`): unlimited minutes on **public** repos; ~2,000 Linux min/mo (`$12` compute) on **private** repos; 500 MB storage | Confirm visibility of `panditbhavik15/PR-SENTINEL` (`ASM-011`) |
| Containers (optional P0 / P1) | Docker Engine / Podman (free on Linux; note Docker Desktop licensing rules for larger companies if relevant — Podman/WSL2 Docker CE avoids commercial Desktop fees!) | Currently **not installed** (`RS-023`) |
| Benchmark datasets | Public OSI-licensed GitHub PRs + synthetic fixtures | Dynamic clone by SHA into gitignored cache on `E:` (`99.9 GB` free) |
| Docs & community | GitHub Markdown, Issues, Discussions, Releases | ₹0 |

## 2. Free-Tier Limits & Practical Constraints (Truth Mode)
1. **CPU-only LLM speed:** On `i5-13420H` + `15.7 GB` RAM without CUDA, 14B/32B models will spill/fail or crawl (`RS-015`, `RS-023`). Budget smoke tests to 3B–7B models on T1 (~500 lines); large 8k-line **LLM** quality runs may require either overnight runs, a contributor's GPU machine, or an explicitly approved one-off API credit budget.
2. **Disk hygiene:** Keep `C:` healthy (`26.3 GB` free); store clones, Ollama model weights (`OLLAMA_MODELS`), and Python venvs on **`E:` (`99.9 GB` free)** or `D:`/`F:`.
3. **Private-repo CI cap:** If repo is private, keep unit tests fast and offline (avoid pulling huge models in Actions); use commit-SHA pinned caching.
4. **No free GitLab/Bitbucket enterprise servers:** P1 adapter development uses mocked HTTP fixtures first; optional free cloud test repos (GitLab.com free, Bitbucket Cloud free) only when owner approves creating test repos.
5. **No free cloud hosting assumed for P1 server:** Self-hosting means *users* run Docker Compose on their own laptop/server/VPC. PR Sentinel does not run a hosted SaaS on the maintainer's dime.

## 3. Target Self-Hosting Paths for Users
- **Tier 1 — Zero-Infra Local CLI (P0):** `pipx install` / `venv` + local `git` + optional `ollama` + optional scanner binaries. Works offline.
- **Tier 2 — CI Runner Self-Hosted (P0):** Drop reusable GitHub Actions workflow (or GitLab CI / Bitbucket Pipelines in P1) into your repo; zero persistent server to operate.
- **Tier 3 — Team Docker Compose (P1):** `docker compose up -d` with reverse proxy (TLS), FastAPI webhook receiver, PostgreSQL, isolated non-root worker, internal Ollama/vLLM host.
- **Tier 4 — Air-Gapped VPC (P1/P2):** Pre-mirrored images, offline OSV DB snapshot, pre-loaded model weights, internal rule bundle, zero outbound internet.

## 4. Paid-Service Guardrail
Do **not** enable OpenAI/Anthropic/cloud GPU/hosted Postgres/domain purchases automatically. Any future cost requires an explicit written entry in `DECISIONS.md` with budget cap and owner sign-off.
