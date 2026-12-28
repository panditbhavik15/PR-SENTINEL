"""Local Ollama ModelProvider adapter (structured JSON, loopback-aware, httpx)."""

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


class OllamaModelProvider:
    """Calls Ollama's local `/api/chat` endpoint with JSON Schema enforcement."""

    provider_id = "ollama"

    def __init__(
        self,
        *,
        base_url: str = "http://127.0.0.1:11434",
        model_name: str = "qwen2.5-coder:7b",
        max_context_tokens: int = 8_192,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.base_url = validate_outbound_url(base_url.rstrip("/"), ()).rstrip("/")
        self.model_name = model_name
        self.max_context_tokens = max_context_tokens
        self.is_external_egress = not is_loopback_url(self.base_url)
        self._transport = transport

    def count_tokens(self, text: str) -> TokenCount:
        return TokenCount(tokens=estimate_tokens(text), estimated=True)

    def healthcheck(self) -> ProviderHealth:
        try:
            with httpx.Client(timeout=5.0, transport=self._transport, follow_redirects=False) as client:
                resp = client.get(f"{self.base_url}/api/tags")
                resp.raise_for_status()
                body = resp.json()
                raw_models = body.get("models", []) if isinstance(body, dict) else []
                if not isinstance(raw_models, list):
                    raw_models = []
                models = [str(m.get("name", "")) for m in raw_models if isinstance(m, dict)]
                installed = any(
                    name == self.model_name or name.startswith(f"{self.model_name}:") for name in models
                )
                detail = (
                    f"model {self.model_name!r} ready"
                    if installed
                    else f"Ollama reachable; model {self.model_name!r} not pulled yet (available: {models[:5]})"
                )
                return ProviderHealth(installed, self.provider_id, self.model_name, detail)
        except (httpx.HTTPError, ValueError) as exc:
            return ProviderHealth(False, self.provider_id, self.model_name, f"Ollama unreachable: {exc}")

    def generate_structured(
        self,
        *,
        system_prompt: str,
        user_payload: str,
        json_schema: dict[str, Any],
        timeout_s: float,
    ) -> StructuredModelResponse:
        t0 = time.monotonic()
        body = {
            "model": self.model_name,
            "stream": False,
            "format": json_schema,
            "options": {"temperature": 0, "num_ctx": self.max_context_tokens},
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_payload},
            ],
        }
        try:
            with httpx.Client(timeout=timeout_s, transport=self._transport, follow_redirects=False) as client:
                resp = client.post(f"{self.base_url}/api/chat", json=body)
        except httpx.TimeoutException as exc:
            raise ModelTimeoutError(f"Ollama timed out after {timeout_s}s") from exc
        except httpx.HTTPError as exc:
            raise ModelUnavailableError(f"Ollama connection failed: {exc}") from exc

        if resp.status_code in (401, 403):
            raise ProviderAuthError(f"Ollama rejected credentials (HTTP {resp.status_code})")
        if resp.status_code == 429:
            raise ProviderRateLimitError("Ollama returned HTTP 429 rate limit")
        if resp.status_code >= 500 or resp.status_code == 404:
            raise ModelUnavailableError(f"Ollama returned HTTP {resp.status_code}")
        if resp.status_code >= 400:
            raise ModelOutputError(f"Ollama rejected request with HTTP {resp.status_code}")

        try:
            envelope = resp.json()
            if not isinstance(envelope, dict):
                raise TypeError("response envelope must be an object")
            raw_content = envelope["message"]["content"]
            if not isinstance(raw_content, str):
                raise TypeError("message content must be a string")
            parsed = json.loads(raw_content)
        except (KeyError, TypeError, ValueError, json.JSONDecodeError) as exc:
            raise ModelOutputError(f"Ollama returned malformed structured JSON: {exc}") from exc

        if not isinstance(parsed, dict):
            raise ModelOutputError("Ollama structured response must be a JSON object")

        tokens_in = _usage_int(envelope.get("prompt_eval_count"), estimate_tokens(user_payload))
        tokens_out = _usage_int(envelope.get("eval_count"), estimate_tokens(raw_content))
        estimated = "prompt_eval_count" not in envelope
        return StructuredModelResponse(
            raw_text=raw_content,
            parsed_json=parsed,
            tokens_in=tokens_in,
            tokens_out=tokens_out,
            latency_ms=max(1, int((time.monotonic() - t0) * 1000)),
            tokens_estimated=estimated,
        )
