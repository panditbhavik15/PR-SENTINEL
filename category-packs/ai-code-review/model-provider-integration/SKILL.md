---
name: model-provider-integration
description: Designs and implements replaceable ModelProvider adapters (deterministic mock, local Ollama, opt-in OpenAI-compatible HTTP endpoints) with structured JSON outputs, token counting, retries, timeouts, circuit breakers, and offline egress guards.
---

# Model Provider Integration

## Purpose
Keep PR Sentinel's review engine completely decoupled from any single LLM vendor, prioritizing local zero-cost inference (Ollama / llama.cpp / vLLM) while allowing clean opt-in swapping to OpenAI-compatible providers.

## Responsibilities
- Implement `ModelProvider` protocol (`API-SPECIFICATION.md`): `mock`, `ollama`, and `openai_compat` (P0).
- Declare accurate `is_external_egress` flag (fail closed when `--offline` is set and endpoint is non-local!).
- Support structured JSON output enforcement (Ollama JSON schema format / OpenAI `response_format` with strict client-side schema fallback validation).
- Expose `count_tokens(text)` returning exact tokenizer counts or explicit `estimated=True` with conservative margin.
- Implement bounded retries (max 3, exponential backoff + jitter on `429`/5xx/transient), timeouts, healthchecks, and circuit-breaker error classification.
- Document local RAM/VRAM sizing and model-card license checks (Ollama software is MIT, but individual weights have distinct licenses — `RS-015`).

## Non-Responsibilities
- Crafting review prompts, evidence validation, or ranking (`ai-review-engineering`).
- Calling paid cloud APIs without explicit opt-in configuration & owner approval.

## Required Inputs
- `API-SPECIFICATION.md`, `RESEARCH_LOG.md` (`RS-015`), `SECURITY-REQUIREMENTS.md` (`SEC-003`, `SEC-004`, `SEC-012`).

## Workflow
1. Implement `MockModelProvider` first for fast, deterministic offline CI tests.
2. Implement `OllamaModelProvider` (default `http://127.0.0.1:11434`, verify loopback-only for `is_external_egress=False`).
3. Implement `OpenAICompatibleProvider` using thin `httpx` client (explicitly opt-in, supports vLLM/llama.cpp/Groq/etc., never logs API keys!).
4. Validate host URLs against SSRF guard in P1 server mode.
5. Run shared `ModelProvider` contract tests (valid JSON, invalid JSON, timeout, `429`, `500`, offline fail-closed, key redaction).

## Outputs
- `ModelProvider` adapters, config schema, contract tests, hardware/model-license sizing reference.

## Constraints
- Zero LLM vendor SDK imports inside `core/`.
- Never log bearer tokens/API keys or full untrusted source code at `INFO` level.
- Never silently fall back from `--offline` local model to a cloud API!

## Acceptance Criteria
- Switching `mock` ↔ `ollama` ↔ `openai_compat` requires config change only (zero code edits in `core/`).
- `--offline` with a remote URL raises an explicit security error before making any socket call.
- Dummy API key never appears in logs, exceptions, or report JSON.

## Verification
- Offline `httpx.MockTransport` contract suite + socket-blocked `--offline` test + real local Ollama smoke test in Stage C M3.

## Handoff Requirements
- Return adapter modules and contract test evidence via `templates/task-handoff.md` to `ai-review-engineering`, `quality-security`, and `hero-orchestrator`.
