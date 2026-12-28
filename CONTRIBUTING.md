# Contributing to PR Sentinel

> **Stage:** `S — SETUP` — This guide prepares contribution workflows ahead of Stage C implementation. Code directories referenced below (`src/`, `tests/`, `benchmarks/`) will be created during Stage C.

Welcome! PR Sentinel is an open-source, local-first AI code review platform governed by the **SCALE + HERO** workflow.

## 1. Core Principles
- **Evidence over claims:** Every bug fix, feature, or benchmark update must include reproducible test output or evidence. Never invent benchmark numbers or claim tests passed without running them.
- **Zero silent skips:** Changes to diff ingestion, classification, or batching must preserve the File-Status Ledger invariant (`REVIEWED + EXCLUDED + FAILED + PENDING == total_files`).
- **Provider-agnostic core:** Keep GitHub/GitLab/Bitbucket SDKs and LLM SDKs out of `core/`.
- **Security first:** Treat all reviewed repo contents as untrusted. Never add `shell=True`, never execute reviewed repo code, and never commit secrets or real tokens in fixtures.
- **Offline-testable:** Core tests must run with zero network calls and zero paid API keys (use the mock model provider).

## 2. Repository Structure (Target)
- `src/pr_sentinel/` — core engine, intelligence, security wrappers, provider adapters, exporters, CLI (Stage C).
- `tests/` — unit, contract, security/adversarial, and large-PR tests (Stage C).
- `benchmarks/` — reproducible manifests & evaluation runner (Stage C).
- `category-packs/ai-code-review/` — 10 domain-specific agent skills.
- `skills/` & `templates/` — SCALE + HERO core orchestration skills & templates.
- Root Markdown specs — `PRD.md`, `REQUIREMENTS.md`, `ARCHITECTURE.md`, `SYSTEM-DESIGN.md`, `DECISIONS.md`, `TASK_BOARD.md`, `PROJECT_STATE.md`.

## 3. Contribution Workflow
1. Check `TASK_BOARD.md` / GitHub Issues to avoid duplicate work; open an issue for non-trivial changes first.
2. Fork & branch (`feat/<topic>`, `fix/<topic>`, `docs/<topic>`).
3. Keep PRs focused and ideally **≤ 400 changed lines** where practical (matching empirical human review limits — `RS-016`).
4. Run lint, type-check, schema checks, and offline tests once Stage C scaffolding exists (`ruff`, `mypy`, `pytest`).
5. Use `.github/PULL_REQUEST_TEMPLATE.md` and list exact commands run + results.
6. Note: **Licensing** is pending final approval (`LICENSE-RECOMMENDATION.md`). Consider DCO sign-off once adopted.

## 4. Reporting Bugs, Feature Requests, and Vulnerabilities
- Bugs: `.github/ISSUE_TEMPLATE/bug_report.md` (see `templates/bug-report.md`).
- Features: `.github/ISSUE_TEMPLATE/feature_request.md`.
- Security vulnerabilities: **Do NOT open public issues** — follow `SECURITY.md`.
- Behavior expectations: `CODE_OF_CONDUCT.md`.

## 5. Local Development Setup (Phase 3)

```bash
python -m venv .venv
# Linux/macOS: source .venv/bin/activate
# Windows: .venv\Scripts\activate
pip install -e ".[ast,server,dev]"
cd web && npm ci && npm run build && cd ..
bash scripts/check.sh          # one command: ruff, mypy, pytest+coverage, web build
# Windows: powershell -File scripts/check.ps1
```

Configuration: copy `.env.example` to `.env` or copy `config.example.yml` to a local YAML file. Use `--model-provider mock --offline` for offline development. See `CI-CD-ARCHITECTURE.md` for model routing, CI/CD variables, security rules, and troubleshooting.

## 6. CI/CD and Language Rules

- Python handles the backend/engine/providers/CI tools; TypeScript handles the dashboard. Add another language only with a measured need and a clear API boundary.
- All GitHub Actions are pinned to commit SHAs and use least-privilege permissions.
- Never run untrusted PR head code with secrets; `ai-review.yml` checks out the trusted base revision and skips publishing on fork PRs.
- Run `scripts/check.sh` or the CI commands before opening a PR. Report only commands and results you actually ran.
