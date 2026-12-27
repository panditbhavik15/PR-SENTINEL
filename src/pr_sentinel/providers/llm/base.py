"""ModelProvider protocol and response/token data types."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Protocol


@dataclass(frozen=True)
class TokenCount:
    tokens: int
    estimated: bool


@dataclass(frozen=True)
class ProviderHealth:
    available: bool
    provider_id: str
    model_name: str
    detail: str = ""


@dataclass(frozen=True)
class StructuredModelResponse:
    raw_text: str
    parsed_json: dict[str, Any]
    tokens_in: int
    tokens_out: int
    latency_ms: int
    finish_reason: str = "stop"
    tokens_estimated: bool = False


class ModelProvider(Protocol):
    """Protocol that keeps the review engine independent of any single LLM vendor."""

    provider_id: str
    model_name: str
    max_context_tokens: int
    is_external_egress: bool

    def count_tokens(self, text: str) -> TokenCount: ...
    def healthcheck(self) -> ProviderHealth: ...
    def generate_structured(
        self,
        *,
        system_prompt: str,
        user_payload: str,
        json_schema: dict[str, Any],
        timeout_s: float,
    ) -> StructuredModelResponse: ...
