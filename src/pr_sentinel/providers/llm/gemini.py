"""Google Gemini Generative Language API ModelProvider adapter (JSON mode, httpx)."""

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


def _retry_after(resp: httpx.Response) -> float | None:
    raw = resp.headers.get("retry-after", "").strip()
    if not raw:
        return None
    try:
        return max(0.0, min(120.0, float(raw)))
    except ValueError:
        return None


class GeminiModelProvider:
    """Calls Gemini's `/v1beta/models/{model}:generateContent` endpoint."""

    provider_id = "gemini"

    def __init__(
        self,
        *,
        base_url: str = "https://generativelanguage.googleapis.com",
        model_name: str = "gemini-2.0-flash",
        api_key: str = "",
        max_context_tokens: int = 1_000_000,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.base_url = validate_outbound_url(base_url.rstrip("/"), ()).rstrip("/")
        self.model_name = model_name
        self._api_key = api_key
        self.max_context_tokens = max_context_tokens
        self.is_external_egress = not is_loopback_url(self.base_url)
        self._transport = transport

    def _headers(self) -> dict[str, str]:
        headers = {"Content-Type": "application/json"}
        if self._api_key:
            headers["x-goog-api-key"] = self._api_key
        return headers

    def count_tokens(self, text: str) -> TokenCount:
        return TokenCount(tokens=estimate_tokens(text), estimated=True)

    def healthcheck(self) -> ProviderHealth:
        if not self._api_key:
            return ProviderHealth(False, self.provider_id, self.model_name, "api_key not configured")
        try:
            with httpx.Client(timeout=5.0, transport=self._transport, follow_redirects=False) as client:
                resp = client.get(
                    f"{self.base_url}/v1beta/models/{self.model_name}", headers=self._headers()
                )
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
            raise ProviderAuthError("Gemini api_key is not configured")
        t0 = time.monotonic()
        schema_hint = (
            "\nReturn ONLY a JSON object that matches this JSON Schema shape: "
            + json.dumps(json_schema, separators=(",", ":"))
        )
        body = {
            "systemInstruction": {"parts": [{"text": system_prompt + schema_hint}]},
            "contents": [{"role": "user", "parts": [{"text": user_payload}]}],
            "generationConfig": {"temperature": 0, "responseMimeType": "application/json"},
        }
        try:
            with httpx.Client(timeout=timeout_s, transport=self._transport, follow_redirects=False) as client:
                resp = client.post(
                    f"{self.base_url}/v1beta/models/{self.model_name}:generateContent",
                    headers=self._headers(),
                    json=body,
                )
        except httpx.TimeoutException as exc:
            raise ModelTimeoutError(f"Gemini timed out after {timeout_s}s") from exc
        except httpx.HTTPError as exc:
            raise ModelUnavailableError(f"Gemini endpoint unreachable: {exc}") from exc

        if resp.status_code in (401, 403):
            raise ProviderAuthError(f"Gemini rejected credentials (HTTP {resp.status_code})")
        if resp.status_code == 429:
            raise ProviderRateLimitError(
                "Gemini returned HTTP 429 rate limit", retry_after_s=_retry_after(resp)
            )
        if resp.status_code >= 500 or resp.status_code == 404:
            raise ModelUnavailableError(f"Gemini returned HTTP {resp.status_code}")
        if resp.status_code >= 400:
            raise ModelOutputError(f"Gemini rejected request with HTTP {resp.status_code}")

        try:
            envelope = resp.json()
            if not isinstance(envelope, dict):
                raise TypeError("response envelope must be an object")
            candidates = envelope.get("candidates")
            if not isinstance(candidates, list) or not candidates:
                raise TypeError("candidates must be a non-empty list")
            first = candidates[0]
            if not isinstance(first, dict):
                raise TypeError("candidate must be an object")
            content = first.get("content")
            if not isinstance(content, dict):
                raise TypeError("candidate content must be an object")
            parts = content.get("parts")
            if not isinstance(parts, list):
                raise TypeError("candidate parts must be a list")
            raw_text = "".join(
                str(part.get("text", "")) for part in parts if isinstance(part, dict)
            )
            parsed = json.loads(raw_text)
            if not isinstance(parsed, dict):
                raise TypeError("structured output must be a JSON object")
        except (KeyError, IndexError, TypeError, ValueError, json.JSONDecodeError) as exc:
            raise ModelOutputError(f"Gemini returned malformed structured output: {exc}") from exc

        usage_raw = envelope.get("usageMetadata")
        usage: dict[str, Any] = usage_raw if isinstance(usage_raw, dict) else {}
        tin = usage.get("promptTokenCount")
        tout = usage.get("candidatesTokenCount")
        tokens_in = tin if isinstance(tin, int) else estimate_tokens(user_payload)
        tokens_out = tout if isinstance(tout, int) else estimate_tokens(raw_text)
        return StructuredModelResponse(
            raw_text=raw_text,
            parsed_json=parsed,
            tokens_in=max(0, tokens_in),
            tokens_out=max(0, tokens_out),
            latency_ms=max(1, int((time.monotonic() - t0) * 1000)),
            tokens_estimated=not usage,
        )
