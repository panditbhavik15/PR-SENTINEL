"""Opt-in OpenAI-compatible HTTP ModelProvider adapter (vLLM, llama.cpp, external APIs)."""

from __future__ import annotations

import json
import time
from typing import Any

import httpx

from pr_sentinel.config import is_loopback_url, validate_outbound_url
from pr_sentinel.core.batcher import estimate_tokens
from pr_sentinel.errors import (
    ModelOutputError,
    ModelTimeoutError,
    ModelUnavailableError,
    ProviderAuthError,
    ProviderRateLimitError,
)
from pr_sentinel.providers.llm.base import ProviderHealth, StructuredModelResponse, TokenCount


def _usage_int(raw: Any, fallback: int) -> int:
    try:
        return max(0, int(raw)) if raw is not None else fallback
    except (TypeError, ValueError):
        return fallback


class OpenAICompatibleProvider:
    """Thin httpx adapter for any OpenAI `/v1/chat/completions`-compatible endpoint."""

    provider_id = "openai_compat"

    def __init__(
        self,
        *,
        base_url: str,
        model_name: str,
        api_key: str = "",
        max_context_tokens: int = 16_384,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.base_url = validate_outbound_url(base_url.rstrip("/"), ()).rstrip("/") if base_url else ""
        self.model_name = model_name
        self._api_key = api_key
        self.max_context_tokens = max_context_tokens
        self.is_external_egress = not is_loopback_url(self.base_url) if self.base_url else True
        self._transport = transport

    def _headers(self) -> dict[str, str]:
        headers = {"Content-Type": "application/json"}
        if self._api_key:
            headers["Authorization"] = f"Bearer {self._api_key}"
        return headers

    def count_tokens(self, text: str) -> TokenCount:
        return TokenCount(tokens=estimate_tokens(text), estimated=True)

    def healthcheck(self) -> ProviderHealth:
        if not self.base_url:
            return ProviderHealth(False, self.provider_id, self.model_name, "base_url not configured")
        try:
            with httpx.Client(timeout=5.0, transport=self._transport, follow_redirects=False) as client:
                resp = client.get(f"{self.base_url}/models", headers=self._headers())
                ok = 200 <= resp.status_code < 300
                return ProviderHealth(ok, self.provider_id, self.model_name, f"HTTP {resp.status_code}")
        except httpx.HTTPError as exc:
            return ProviderHealth(False, self.provider_id, self.model_name, f"unreachable: {exc}")

    def generate_structured(
        self,
        *,
        system_prompt: str,
        user_payload: str,
        json_schema: dict[str, Any],
        timeout_s: float,
    ) -> StructuredModelResponse:
        if not self.base_url:
            raise ModelUnavailableError("openai_compat base_url is not configured")
        t0 = time.monotonic()
        body = {
            "model": self.model_name,
            "temperature": 0,
            "response_format": {
                "type": "json_schema",
                "json_schema": {"name": "pr_sentinel_findings", "schema": json_schema},
            },
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_payload},
            ],
        }
        try:
            with httpx.Client(timeout=timeout_s, transport=self._transport, follow_redirects=False) as client:
                resp = client.post(
                    f"{self.base_url}/chat/completions", headers=self._headers(), json=body
                )
        except httpx.TimeoutException as exc:
            raise ModelTimeoutError(f"model endpoint timed out after {timeout_s}s") from exc
        except httpx.HTTPError as exc:
            raise ModelUnavailableError(f"model endpoint unreachable: {exc}") from exc

        if resp.status_code in (401, 403):
            raise ProviderAuthError(f"model endpoint rejected credentials (HTTP {resp.status_code})")
        if resp.status_code == 429:
            raise ProviderRateLimitError("model endpoint returned HTTP 429 rate limit")
        if resp.status_code >= 500:
            raise ModelUnavailableError(f"model endpoint returned HTTP {resp.status_code}")
        if resp.status_code >= 400:
            raise ModelOutputError(f"model endpoint returned HTTP {resp.status_code}")

        try:
            envelope = resp.json()
            if not isinstance(envelope, dict):
                raise TypeError("response envelope must be an object")
            raw_content = envelope["choices"][0]["message"]["content"]
            if not isinstance(raw_content, str):
                raise TypeError("message content must be a string")
            parsed = json.loads(raw_content)
        except (KeyError, IndexError, TypeError, ValueError, json.JSONDecodeError) as exc:
            raise ModelOutputError(f"malformed structured response from endpoint: {exc}") from exc

        if not isinstance(parsed, dict):
            raise ModelOutputError("structured response must be a JSON object")

        raw_usage = envelope.get("usage")
        usage: dict[str, Any] = raw_usage if isinstance(raw_usage, dict) else {}
        tokens_in = _usage_int(usage.get("prompt_tokens"), estimate_tokens(user_payload))
        tokens_out = _usage_int(usage.get("completion_tokens"), estimate_tokens(raw_content))
        estimated = not usage
        return StructuredModelResponse(
            raw_text=raw_content,
            parsed_json=parsed,
            tokens_in=tokens_in,
            tokens_out=tokens_out,
            latency_ms=max(1, int((time.monotonic() - t0) * 1000)),
            tokens_estimated=estimated,
        )
