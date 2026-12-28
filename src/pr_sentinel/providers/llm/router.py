"""Intelligent role-based model router with fallback, retries, jitter, and usage stats."""

from __future__ import annotations

import random
import re
import threading
import time
from collections.abc import Callable
from typing import Any

from pr_sentinel.config import ModelRouteTarget, ModelRoutingConfig
from pr_sentinel.errors import (
    ModelOutputError,
    ModelTimeoutError,
    ModelUnavailableError,
    ProviderAuthError,
    ProviderRateLimitError,
)
from pr_sentinel.providers.llm.base import ProviderHealth, StructuredModelResponse, TokenCount

_AGENT_ROLE_RE = re.compile(r"AGENT ROLE:\s*([a-z_]+)")


def classify_prompt_role(system_prompt: str, user_payload: str) -> str:
    """Map an agent prompt to a logical routing role."""
    del user_payload
    if "FIX GENERATION" in system_prompt or "Fix Proposal Batch" in system_prompt:
        return "deep"
    match = _AGENT_ROLE_RE.search(system_prompt)
    agent = match.group(1) if match else ""
    if agent == "security":
        return "security"
    if agent in ("bug_detection", "architecture"):
        return "deep"
    if agent in ("performance", "test_quality"):
        return "fast"
    return "standard"


class ModelRouter:
    """ModelProvider that selects provider/model by role and fails over safely."""

    provider_id = "router"
    model_name = "router"
    max_context_tokens = 16_384

    def __init__(
        self,
        routing: ModelRoutingConfig,
        *,
        provider_factory: Callable[[str, str], Any],
        is_external_egress: bool = False,
        sleep_fn: Callable[[float], None] | None = None,
        jitter_fn: Callable[[float], float] | None = None,
    ) -> None:
        self.routing = routing
        self._provider_factory = provider_factory
        self.is_external_egress = is_external_egress
        self._sleep = sleep_fn or time.sleep
        self._jitter = jitter_fn or (lambda upper: random.uniform(0.0, upper) if upper > 0 else 0.0)  # noqa: S311
        self._lock = threading.Lock()
        self._providers: dict[tuple[str, str], Any] = {}
        self._stats: dict[str, dict[str, float]] = {}

    def _provider_for(self, target: ModelRouteTarget) -> Any:
        key = (target.provider, target.model)
        with self._lock:
            provider = self._providers.get(key)
            if provider is None:
                provider = self._provider_factory(target.provider, target.model)
                self._providers[key] = provider
            return provider

    def _route_chain(self, role: str) -> list[ModelRouteTarget]:
        primary = self.routing.route_for(role)
        chain = [primary]
        for target in self.routing.fallbacks:
            if all((target.provider, target.model) != (t.provider, t.model) for t in chain):
                chain.append(target)
        return chain

    def _record(
        self,
        key: str,
        *,
        success: bool,
        retry: bool = False,
        fallback: bool = False,
        tokens_in: int = 0,
        tokens_out: int = 0,
        latency_ms: int = 0,
    ) -> None:
        with self._lock:
            stat = self._stats.setdefault(
                key,
                {
                    "requests": 0,
                    "successes": 0,
                    "failures": 0,
                    "retries": 0,
                    "fallbacks": 0,
                    "tokens_in": 0,
                    "tokens_out": 0,
                    "latency_ms": 0,
                },
            )
            stat["requests"] += 1
            stat["successes" if success else "failures"] += 1
            if retry:
                stat["retries"] += 1
            if fallback:
                stat["fallbacks"] += 1
            stat["tokens_in"] += tokens_in
            stat["tokens_out"] += tokens_out
            stat["latency_ms"] += latency_ms

    def stats_snapshot(self) -> dict[str, Any]:
        with self._lock:
            routes = {key: dict(value) for key, value in self._stats.items()}
        totals = {
            field: sum(float(value[field]) for value in routes.values())
            for field in ("requests", "successes", "failures", "retries", "fallbacks", "tokens_in", "tokens_out", "latency_ms")
        }
        return {"routes": routes, "totals": totals}

    def count_tokens(self, text: str) -> TokenCount:
        from pr_sentinel.core.batcher import estimate_tokens

        return TokenCount(tokens=estimate_tokens(text), estimated=True)

    def healthcheck(self) -> ProviderHealth:
        target = self.routing.route_for("standard")
        try:
            health = self._provider_for(target).healthcheck()
        except Exception as exc:
            return ProviderHealth(False, self.provider_id, self.model_name, f"route error: {exc}")
        return ProviderHealth(
            bool(health.available),
            self.provider_id,
            f"{target.provider}:{target.model}",
            health.detail,
        )

    def _backoff(self, attempt: int, retry_after_s: float | None = None) -> float:
        delay = min(
            self.routing.backoff_max_s,
            self.routing.backoff_base_s * (2 ** max(0, attempt - 1)),
        )
        delay += self._jitter(self.routing.backoff_base_s * 0.25)
        if retry_after_s is not None:
            delay = max(delay, min(self.routing.backoff_max_s, retry_after_s))
        return max(0.0, delay)

    def generate_structured(
        self,
        *,
        system_prompt: str,
        user_payload: str,
        json_schema: dict[str, Any],
        timeout_s: float,
    ) -> StructuredModelResponse:
        role = classify_prompt_role(system_prompt, user_payload)
        chain = self._route_chain(role)
        if not chain:
            raise ModelUnavailableError("no model routes are configured")
        last_error: Exception | None = None
        max_attempts = 1 + self.routing.retry_attempts
        for target_index, target in enumerate(chain):
            key = f"{role}:{target.provider}:{target.model}"
            provider = self._provider_for(target)
            for attempt in range(1, max_attempts + 1):
                call_t0 = time.monotonic()
                try:
                    response = provider.generate_structured(
                        system_prompt=system_prompt,
                        user_payload=user_payload,
                        json_schema=json_schema,
                        timeout_s=timeout_s,
                    )
                    self._record(
                        key,
                        success=True,
                        fallback=target_index > 0,
                        tokens_in=response.tokens_in,
                        tokens_out=response.tokens_out,
                        latency_ms=response.latency_ms,
                    )
                    return response
                except (ModelTimeoutError, ModelUnavailableError, ProviderRateLimitError) as exc:
                    last_error = exc
                    self._record(
                        key,
                        success=False,
                        retry=attempt < max_attempts,
                        fallback=target_index > 0,
                        latency_ms=max(1, int((time.monotonic() - call_t0) * 1000)),
                    )
                    if attempt < max_attempts:
                        retry_after = getattr(exc, "retry_after_s", None)
                        self._sleep(self._backoff(attempt, retry_after))
                        continue
                    break
                except (ModelOutputError, ProviderAuthError) as exc:
                    last_error = exc
                    self._record(
                        key,
                        success=False,
                        fallback=target_index > 0,
                        latency_ms=max(1, int((time.monotonic() - call_t0) * 1000)),
                    )
                    break
        if last_error is not None:
            raise last_error
        raise ModelUnavailableError("all model routes failed without an error")
