---
name: repository-code-intelligence
description: Builds lightweight Tree-sitter CST parsing, enclosing symbol extraction, import and caller/callee dependency graphs, and cross-file interface-contract digests without executing untrusted repository code.
---

# Repository Code Intelligence

## Purpose
Give PR Sentinel structural understanding of changed code and cross-file relationships using fast, safe, MIT-licensed Tree-sitter parsing — zero untrusted code execution and zero heavy vector DB requirement in MVP.

## Responsibilities
- Wrap `py-tree-sitter` language grammars (Python & TypeScript/JavaScript in P0; Go/Java/Rust/etc. in P1).
- Map changed diff hunks to enclosing AST/CST units (functions, methods, classes, interfaces, exports).
- Extract imports, exports, modified signatures, and bounded call-site relationships into a lightweight `DependencyGraph`.
- Generate compact cross-file **interface-contract digests** (signature/type/route/schema diffs + affected callers) for cross-file review.
- Handle syntax errors, huge files, parse timeouts, and unsupported languages gracefully (`parse_mode=text_fallback`).

## Non-Responsibilities
- Executing compilers, typecheckers, LSP plugins, or repo build scripts on untrusted code.
- LLM batching/checkpoint orchestration (`large-pr-analysis`) or prompt crafting (`ai-review-engineering`).

## Required Inputs
- `NormalizedDiff`, sandboxed read-only workspace snapshot, language grammar registry, per-file byte/timeout limits.

## Workflow
1. Detect language deterministically by extension/shebang/content hints.
2. Enforce file-size cap (default 1 MB AST parse limit) and per-file timeout (default 2 s).
3. Parse CST via Tree-sitter; recover gracefully on syntax-error nodes without crashing.
4. Intersect changed line spans with CST nodes to capture full enclosing definitions.
5. Resolve lightweight relative/local imports and exported symbols within bounded hop depth (default 2).
6. Emit `DependencyGraph` JSON + `InterfaceContractDigest[]` for `large-pr-analysis` and `ai-review-engineering`.

## Outputs
- Parser registry, symbol extractor, import/dependency graph builder, contract-digest generator, unsupported-language fallback, grammar license record.

## Constraints
- Never execute untrusted repo code or follow symlinks outside workspace.
- Verify SPDX license of every bundled Tree-sitter grammar package before adding it.
- Keep memory bounded — stream/parse per file, do not hold full monorepo CSTs in RAM.

## Acceptance Criteria
- Correctly extracts enclosing Python & TS/JS functions/classes on valid and syntax-broken files.
- Cross-file fixture (changed signature in module A, caller in module B) produces a dependency edge connecting A and B.
- Unsupported language (e.g., Haskell/Elixir) falls back cleanly to `text_fallback` without dropping the file.

## Verification
- Unit tests covering valid, syntax-error, minified, oversized, symlink, and unsupported-language fixtures; verify Python 3.11–3.14 wheel compatibility.

## Handoff Requirements
- Return `DependencyGraph`, `InterfaceContractDigest[]`, and parse telemetry via `templates/task-handoff.md` to `large-pr-analysis`.
