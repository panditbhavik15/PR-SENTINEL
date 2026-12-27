# Category Pack: `ai-code-review`

Domain-specific reusable skills for **PR Sentinel** (open-source, self-hostable AI code review platform). Extends the eight SCALE + HERO core skills without duplicating their orchestration, general engineering, UX, QA, DevOps, or launch responsibilities.

## Activation Criteria
Activate individual skills from this pack whenever a task touches multi-platform Git adapters, large-PR completeness pipelines, Tree-sitter repo intelligence, structured AI review prompting/validation, hybrid deterministic+AI security review, false-positive evaluation, benchmarking, or replaceable model-provider adapters.

## Skill Index & Stage Mapping

| Skill | Primary Stages | Priority | Focus |
|---|---|---|---|
| `github-integration` | C, A, L | P0 | GitHub REST/Actions adapter, pagination, `406` clone fallback, SARIF upload, fork safety |
| `gitlab-integration` | C, A, L | P1 | GitLab Cloud/Self-Managed MR adapter, token auth, SARIF & Code Climate reports |
| `bitbucket-integration` | C, A, L | P1 | Bitbucket Cloud/Data Center PR adapter, 8k-line/200-file fallback |
| `large-pr-analysis` | S, C, A | P0 | Diff normalization, classification, ledger invariant, grouping, batching, resume |
| `repository-code-intelligence` | S, C | P0 | Tree-sitter CST parsing, enclosing symbol extraction, import/dependency graph |
| `ai-review-engineering` | C | P0 | Structured prompts, bug/cross-file passes, delimiter framing, evidence validation |
| `security-code-review` | S, C, A, L | P0 | Hybrid SAST/secrets/SCA orchestration, provenance tagging, LLM01 & redaction |
| `false-positive-evaluation` | C, A, E | P0 | Precision/recall/noise analysis, dedup tuning, honest confidence labeling |
| `benchmark-engineering` | S, C, A, E | P0 | Tiered public PR dataset, reproducible harness, perf/completeness reporting |
| `model-provider-integration` | C, A | P0 | `ModelProvider` adapters (mock, Ollama, OpenAI-compat), token counting, retries |

## Core Skill Boundary
- All skills return deliverables and evidence to `hero-orchestrator` using `templates/task-handoff.md`.
- Core skills (`software-engineering`, `quality-security`, `research-specialist`, etc.) remain the owners of general software delivery, overarching threat modeling, research synthesis, CI/CD, and release approval.
