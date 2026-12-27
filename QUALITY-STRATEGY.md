# Quality Strategy — PR Sentinel

> **Owner:** `quality-security` (simulated sequentially by HERO)
> **Stage:** `S — SETUP` | **Task:** `PR-006`, `PR-015`, `PR-021` | **Last updated:** `2026-12-27`

## 1. Quality Philosophy
PR Sentinel reviews code for real bugs — so its own pipeline must be deterministic, testable offline, and honest about uncertainty. **No LLM is needed to run core unit, integration, contract, or security-boundary tests.**

## 2. Test Pyramid & Coverage Layers

| Layer | Purpose | Runs Offline / ₹0? | Planned Location (Stage C) |
|---|---|---|---|
| **Static checks** | Formatting, lint (`ruff`), strict typing (`mypy`), JSON Schema validation | Yes | CI + local |
| **Unit tests** | Diff normalization, file classification, ledger invariants, AST extraction, grouping, token budgeting, dedup, evidence validator, ranker, redactor, SARIF export | Yes (mock LLM) | `tests/unit/` |
| **Property / invariant tests** | Fuzz-like checks: `len(ledger) == len(changed_files)` always; no secret survives redaction; line ranges always `1 <= start <= end <= file_len` | Yes | `tests/unit/test_invariants.py` |
| **Adapter contract tests** | Same test suite executed against `LocalGitAdapter`, mocked `GitHubAdapter` (and `GitLab`/`Bitbucket` in P1), and `ModelProvider` implementations | Yes (`httpx.MockTransport`) | `tests/contracts/` |
| **Security & adversarial tests** | Indirect prompt injection, path traversal, symlinks, shell metacharacters, zip/minified bombs, dummy secrets, offline egress block | Yes | `tests/security/` |
| **Large-PR & crash-resume integration** | 500 / 2,500 / 8,000-line synthetic & public diff fixtures; killed mid-run → `--resume` parity check; API `406` → clone fallback check | Yes (mock LLM) | `tests/integration/` |
| **Real-model smoke tests** | End-to-end run against local Ollama (3B–7B quantized on dev host) + optional GPU/BYOK runs | Local Ollama free; opt-in | `benchmarks/` (marked explicitly) |
| **Benchmark evaluation** | Reproducible P/R/F1/FP/dup/completeness/perf suite (`BENCHMARK-PLAN.md`) | Yes (public repos + local) | `benchmarks/` |
| **Accessibility (P1 Web UI)** | Keyboard navigation, focus rings, contrast, ARIA, non-color-only severity badges (WCAG 2.2 AA baseline) | Yes | Stage C P1 / Launch |

## 3. Finding-Quality & False-Positive Controls
1. **Evidence verification gate:** Every AI finding must cite an existing path, valid line range, and snippet matching normalized code (drop invalid citations to `rejected_findings[]`).
2. **Changed-line prioritization:** Clearly separate `changed_line` issues from `context_line` / `cross_file` issues (prevent nagging on untouched legacy code — lesson from Reviewdog `RS-008`).
3. **Deduplication & root-cause clustering:** Merge overlapping-batch duplicates and fuse scanner + AI hits.
4. **Confidence honesty:** Categorical heuristic labels (`low` / `medium` / `high`) + `confidence_basis`; never claim calibrated probabilities until measured against labelled ground truth (Brier score / reliability diagram).
5. **Human-in-the-loop publishing:** Default `--dry-run`; explicit `--publish`; idempotent comment updates.

## 4. Defect Severity & Release Gate Rules
- **Critical / Blocker:** Silent file drop, untrusted code execution, secret leak, broken offline guarantee, broken webhook auth (P1), scanner-finding suppression by prompt injection → **blocks release/merge**.
- **High:** Wrong provenance label, invalid SARIF schema, broken `--resume`, crash on standard UTF-8 diff, fabricated citation passing validator → **blocks Stage C/L gate**.
- **Medium:** Suboptimal batching, minor false-positive spike, unsupported-language fallback formatting glitch → **tracked with owner/workaround**.
- **Low:** Cosmetic Markdown formatting, minor CLI help polish.

## 5. Defect Tracking Convention
Use `templates/bug-report.md` (with reproduction steps, evidence, severity, owner, regression test link) inside repository Issues or `bugs/` during Stage C.
