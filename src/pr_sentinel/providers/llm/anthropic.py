"""Anthropic Messages API ModelProvider adapter with tool-based structured output."""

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

ANTHROPIC_VERSION = "2023-06-01"
_TOOL_NAME = "emit_structured_output"


def _retry_after(resp: httpx.Response) -> float | None:
    raw = resp.headers.get("retry-after", "").strip()
    if not raw:
        return None
    try:
        return max(0.0, min(120.0, float(raw)))
    except ValueError:
        return None


class AnthropicModelProvider:
    """Calls Anthropic's `/v1/messages` endpoint and parses tool-use JSON."""

    provider_id = "anthropic"

    def __init__(
        self,
        *,
        base_url: str = "https://api.anthropic.com",
        model_name: str = "claude-3-5-haiku-latest",
        api_key: str = "",
        max_context_tokens: int = 200_000,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.base_url = validate_outbound_url(base_url.rstrip("/"), ()).rstrip("/")
        self.model_name = model_name
        self._api_key = api_key
        self.max_context_tokens = max_context_tokens
        self.is_external_egress = not is_loopback_url(self.base_url)
        self._transport = transport

    def _headers(self) -> dict[str, str]:
        headers = {
            "Content-Type": "application/json",
            "anthropic-version": ANTHROPIC_VERSION,
        }
        if self._api_key:
            headers["x-api-key"] = self._api_key
        return headers

    def count_tokens(self, text: str) -> TokenCount:
        return TokenCount(tokens=estimate_tokens(text), estimated=True)

    def healthcheck(self) -> ProviderHealth:
        if not self._api_key:
            return ProviderHealth(False, self.provider_id, self.model_name, "api_key not configured")
        try:
            with httpx.Client(timeout=5.0, transport=self._transport, follow_redirects=False) as client:
                resp = client.get(f"{self.base_url}/v1/models", headers=self._headers())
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
        if not self._api_key:
            raise ProviderAuthError("Anthropic api_key is not configured")
        t0 = time.monotonic()
        body = {
            "model": self.model_name,
            "max_tokens": 4096,
            "temperature": 0,
            "system": system_prompt,
            "messages": [{"role": "user", "content": user_payload}],
            "tools": [
                {
                    "name": _TOOL_NAME,
                    "description": "Return the structured JSON result matching the provided schema.",
                    "input_schema": json_schema,
                }
            ],
            "tool_choice": {"type": "tool", "name": _TOOL_NAME},
        }
        try:
            with httpx.Client(timeout=timeout_s, transport=self._transport, follow_redirects=False) as client:
                resp = client.post(f"{self.base_url}/v1/messages", headers=self._headers(), json=body)
        except httpx.TimeoutException as exc:
            raise ModelTimeoutError(f"Anthropic timed out after {timeout_s}s") from exc
        except httpx.HTTPError as exc:
            raise ModelUnavailableError(f"Anthropic endpoint unreachable: {exc}") from exc

        if resp.status_code in (401, 403):
            raise ProviderAuthError(f"Anthropic rejected credentials (HTTP {resp.status_code})")
        if resp.status_code == 429:
            raise ProviderRateLimitError(
                "Anthropic returned HTTP 429 rate limit", retry_after_s=_retry_after(resp)
            )
        if resp.status_code >= 500 or resp.status_code == 404:
            raise ModelUnavailableError(f"Anthropic returned HTTP {resp.status_code}")
        if resp.status_code >= 400:
            raise ModelOutputError(f"Anthropic rejected request with HTTP {resp.status_code}")

        try:
            envelope = resp.json()
            if not isinstance(envelope, dict):
                raise TypeError("response envelope must be an object")
            content = envelope.get("content")
            if not isinstance(content, list):
                raise TypeError("content must be a list")
            parsed: dict[str, Any] | None = None
            raw_text = ""
            for block in content:
                if not isinstance(block, dict):
                    continue
                if block.get("type") == "tool_use" and isinstance(block.get("input"), dict):
                    parsed = block["input"]
                    raw_text = json.dumps(parsed)
                    break
                text = block.get("text")
                if isinstance(text, str):
                    raw_text += text
            if parsed is None:
                parsed = json.loads(raw_text)
            if not isinstance(parsed, dict):
                raise TypeError("structured output must be a JSON object")
        except (KeyError, TypeError, ValueError, json.JSONDecodeError) as exc:
            raise ModelOutputError(f"Anthropic returned malformed structured output: {exc}") from exc

        usage_raw = envelope.get("usage")
        usage: dict[str, Any] = usage_raw if isinstance(usage_raw, dict) else {}
        tokens_in_raw = usage.get("input_tokens")
        tokens_out_raw = usage.get("output_tokens")
        tokens_in = tokens_in_raw if isinstance(tokens_in_raw, int) else estimate_tokens(user_payload)
        tokens_out = tokens_out_raw if isinstance(tokens_out_raw, int) else estimate_tokens(raw_text)
        return StructuredModelResponse(
            raw_text=raw_text,
            parsed_json=parsed,
            tokens_in=max(0, tokens_in),
            tokens_out=max(0, tokens_out),
            latency_ms=max(1, int((time.monotonic() - t0) * 1000)),
            tokens_estimated=not usage,
        )
