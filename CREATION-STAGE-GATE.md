# SCALE Stage Gate Review — Creation (Stage C Exit Gate)

- **Project:** PR Sentinel
- **Stage:** `C — CREATION` (Milestones 1–9)
- **Reviewer:** `hero-orchestrator` + `quality-security` (simulated sequentially in `tools-assisted single agent` mode)
- **Review date:** `2026-12-27`
- **Gate status:** **`CONDITIONAL PASS`** *(do NOT begin Stage A — AUTOMATION until conditions are reviewed/accepted)*

## Required deliverables

| Deliverable | Required? | Present? | Evidence / location | Notes |
|---|---|---|---|---|
| Installable backend package & CLI | Yes | Yes | `pyproject.toml`, `src/pr_sentinel/`, `.venv` editable install | `doctor`, `review`, `status`, `explain-exclusions`, `export`, `db purge`, `bench`, `serve` |
| Provider-independent core review engine | Yes | Yes | `src/pr_sentinel/core/`, `tests/test_architecture_boundaries.py` | Zero Git/LLM/web/sqlite imports in `core/` |
| Large-PR pipeline & code intelligence | Yes | Yes | `core/{grouping,batcher,engine}.py`, `intelligence/{parser,graph}.py` | Tree-sitter Py/JS/TS/TSX + fallback; SQLite checkpoint resume |
| Model provider layer | Yes | Yes | `src/pr_sentinel/providers/llm/{base,mock,ollama,openai_compat,prompts}.py` | Ollama live run `NOT RUN` (daemon absent) |
| Hybrid security & provenance | Yes | Yes | `src/pr_sentinel/security/`, `core/redaction.py`, `exporters/sarif.py` | `builtin-static` live; external scanner binaries not installed |
| Git adapters (`local`, GitHub, GitLab, Bitbucket) | Yes | Yes | `src/pr_sentinel/providers/git/{local,github,gitlab,bitbucket}.py` | `local` live-tested; 3 remote adapters `MOCK-TESTED` |
| 10-screen Web UI served by FastAPI | Yes | Yes | `web/`, `src/pr_sentinel/server/app.py` | `npm run build` OK (`1.55s`); `GET /` returns `200` + `<div id="root">` |
| SQLite WAL store + migrations | Yes | Yes | `src/pr_sentinel/storage/{migrations,sqlite_store}.py` | Tested incl. resume & `db purge` |
| Automated test suite & QA checks | Yes | Yes | `tests/`, `pyproject.toml` | `24 passed`, `81%` cov, `ruff` 0, `mypy 2.4.1` 0 |
| Benchmark reports (honest `NOT RUN` + mock) | Yes | Yes | `benchmarks/`, `BASELINE-RESULTS.md`, `PERFORMANCE-REPORT.md` | 5 synthetic mock tiers executed; real-LLM `NOT RUN` |
| Open-source docs (without premature `LICENSE`) | Yes | Yes | `README.md`, `CONTRIBUTING.md`, `SECURITY.md`, `CODE_OF_CONDUCT.md`, `.github/` | `LICENSE_EXISTS=False` (`DEC-014`/`DEC-016`) |
| Shared records updated | Yes | Yes | `PROJECT_STATE.md`, `TASK_BOARD.md`, `DECISIONS.md`, `manifest.json` | `CR-001`–`CR-022` recorded; `PR-001`–`PR-022` preserved |

## Acceptance criteria (All 12 PROMPT 02 Stage C Exit Criteria)

| # | Criterion | Result: PASS / CONDITIONAL / FAIL | Evidence & Test Result | Remaining Issue | Owner / Next Action |
|---|---|---|---|---|---|
| 1 | Approved MVP runs using documented instructions | `PASS` | Editable `.venv` install, `doctor`, `bench`, `pytest`, `npm run build`, FastAPI `GET /` (`200`) & `GET /api/v1/health` (`200 {"status":"ok","version":"0.1.0"}`) | `Dockerfile`/`docker-compose.yml` not built locally (Docker absent) | `automation-devops`: build/smoke-test containers in Stage A host with Docker |
| 2 | Core review engine works | `PASS` | `src/pr_sentinel/core/`, `test_architecture_boundaries.py`, `test_core_pipeline.py`, `test_real_local_git_repo_cli_and_fastapi_e2e` | None | None |
| 3 | Large PR processing flow is functional | `PASS` | `grouping.py`, `batcher.py`, `test_e2e_and_large_pr.py` (8k + crash/resume parity), `bench_mock.json` (`500`–`50,000` lines `COMPLETED`, `0` failed batches) | Real-LLM large-PR memory/latency still untested | `benchmark-engineering`: re-run on host with Ollama/GPU |
| 4 | Every input file has a transparent processing status | `PASS` | `ledger.py` enforces `REVIEWED` / `EXCLUDED` / `FAILED` / `PENDING` with explicit reasons; `accounted_pct=100.0%` across all 5 synthetic tiers | None | None |
| 5 | Findings contain verifiable evidence | `PASS` | `evidence.py`, JSON Schema tests (`schemas/finding.schema.json`), `dedup.py`, `ranker.py`, uncalibrated confidence labels | Real-world FP calibration pending labelled OSS PRs | `false-positive-evaluation`: run on held-out OSS dataset |
| 6 | Model integration works or documented provider limitations are clear | `CONDITIONAL` | `ModelProvider` protocol, `mock`, `ollama`, `openai_compat` implemented & contract-tested; `doctor` reports `ollama/qwen2.5-coder:7b: available=False (WinError 10061)` | Live Ollama inference `NOT RUN` (not installed on host) | `model-provider-integration`: install Ollama + 3B–7B model & run T1/T2 smoke review |
| 7 | Required security functionality is tested | `CONDITIONAL` | `security/prompt_guard.py`, `core/redaction.py`, `builtin-static` live-tested, webhook HMAC/replay & path-traversal tests pass, canonical 3 provenance labels (`DEC-017`), SARIF 2.1.0 validated | `gitleaks`, `osv-scanner`, `opengrep` binaries not installed (`NOT_INSTALLED`); `semgrep-rules` intentionally unbundled | `security-code-review`: install OSS scanner binaries & verify `opengrep-rules` SPDX license |
| 8 | Required Git integrations meet documented acceptance criteria | `CONDITIONAL` | `local`: `LIVE-INTEGRATION-TESTED`; `github`, `gitlab`, `bitbucket`: `IMPLEMENTED` & `MOCK-TESTED` (`tests/contracts/test_providers.py`) | Zero live remote API tokens / sandboxes available | `github-integration` / `gitlab-integration` / `bitbucket-integration`: run `@pytest.mark.live` when authorized tokens exist |
| 9 | Core automated tests pass | `PASS` | `ruff` 0 issues; `mypy 2.4.1 --platform linux` 0 issues (48 files); `pytest` `24 passed, 1 warning in 2.23s`; coverage `81%` (≥ `70%` target) | Local `mypy 2.5.0` mypyc DLL blocked by Windows AppControl (worked around via `mypy 2.4.1`); 1 Starlette `httpx2` deprecation warning | `quality-security`: run CI on Linux runner in Stage A |
| 10 | Benchmark results reflect actual execution | `PASS` | `benchmarks/runs/bench_mock.json` recorded verbatim in `BASELINE-RESULTS.md` Section 4 & `PERFORMANCE-REPORT.md` Section 2A; real-LLM rows honestly `NOT RUN` | Real-LLM & public OSS PR runs `NOT RUN`; `peak_rss_mb` unavailable on Windows | `benchmark-engineering`: capture RSS on Linux + execute real-LLM tiers |
| 11 | Important limitations are documented | `PASS` | `README.md`, `PROJECT_STATE.md`, `BASELINE-RESULTS.md`, `PERFORMANCE-REPORT.md` explicitly list missing binaries, mock-only limits, uncalibrated confidence, incomplete security caveat, missing `LICENSE` | None | None |
| 12 | Project is ready for next SCALE stage | `CONDITIONAL` | Codebase, tests, UI, docs, and task board are clean and self-contained | Pending owner review of this gate + `LICENSE` choice (`DEC-014`/`DEC-016`) + repo visibility (`ASM-011`) | Owner / `hero-orchestrator`: approve gate, license, and Stage A kickoff |

## Risks and open issues

- **Critical:** None blocking local Stage C MVP operation.
- **High:**
  - Live LLM inference (`ollama`), external scanners (`gitleaks`, `osv-scanner`, `opengrep`), and live GitHub/GitLab/Bitbucket tests are `NOT RUN` — do **not** market or deploy PR Sentinel as live-verified on those integrations yet.
  - Real-LLM precision/recall/latency benchmarks are `NOT RUN` — mock plumbing metrics do not prove model review accuracy.
- **Medium:**
  - No `LICENSE` file applied yet (`DEC-014` / `DEC-016`) — blocks public open-source distribution (Stage L).
  - `Dockerfile`/`docker-compose.yml` not built locally (Docker absent).
  - `mypy 2.5.0` DLL blocked by Windows AppControl on dev machine (`mypy 2.4.1` passed cleanly); `peak_rss_mb` unavailable on Windows.
  - Automated browser visual/accessibility audit of the 10-screen UI not executed yet.
- **Accepted by / rationale:** Proceeding through Stage C under `DEC-016`–`DEC-018` with ₹0 budget and zero fabricated evidence.

## Decision

- **Gate outcome:** **`CONDITIONAL PASS`**
- **Conditions:**
  1. Owner explicitly reviews and accepts the honest `MOCK-TESTED` / `NOT RUN` boundaries above before enabling public claims or automated deployments.
  2. Owner selects the open-source license (`Apache-2.0` recommended, `MIT`, or `AGPL-3.0`) before Stage L public release.
  3. Re-run `ollama`, `gitleaks`, `osv-scanner`, `opengrep`, Docker builds, real-LLM OSS PR benchmarks, and authorized remote Git adapter live tests before moving past Stage A/E release gates.
- **Corrective tasks:** None required to complete Stage C local MVP; follow-up items tracked in `TASK_BOARD.md` (`CR-010`, `CR-019`, `CR-022`).
- **Authorised decision-maker:** Repository / Project Owner
- **Next SCALE stage (only if approved):** `Stage A — AUTOMATION` *(NOT started in this session)*
