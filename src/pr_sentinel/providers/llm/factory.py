"""Provider construction from SentinelConfig, including the routed model provider."""

from __future__ import annotations

from pr_sentinel.config import ModelProviderName, SentinelConfig
from pr_sentinel.errors import ConfigError
from pr_sentinel.providers.llm.anthropic import AnthropicModelProvider
from pr_sentinel.providers.llm.base import ModelProvider
from pr_sentinel.providers.llm.gemini import GeminiModelProvider
from pr_sentinel.providers.llm.mock import MockModelProvider
from pr_sentinel.providers.llm.ollama import OllamaModelProvider
from pr_sentinel.providers.llm.openai_compat import OpenAICompatibleProvider


def build_direct_provider(
    config: SentinelConfig,
    provider_name: str,
    model_name: str | None = None,
    *,
    transport: object | None = None,
) -> ModelProvider:
    """Build one concrete provider adapter without router fallback."""
    model = model_name or (
        {
            "ollama": config.model_name,
            "openai_compat": config.model_name,
            "anthropic": "claude-3-5-haiku-latest",
            "gemini": "gemini-2.0-flash",
        }.get(provider_name, config.model_name)
    )
    http_transport = transport if transport is not None else None  # tests inject httpx transports
    if provider_name == "mock":
        return MockModelProvider(model_name=model if model_name else "mock-deterministic-v1")
    if provider_name == "ollama":
        return OllamaModelProvider(
            base_url=config.ollama_base_url,
            model_name=model,
            transport=http_transport,  # type: ignore[arg-type]
        )
    if provider_name == "openai_compat":
        return OpenAICompatibleProvider(
            base_url=config.openai_compat_base_url,
            model_name=model,
            api_key=config.openai_compat_api_key.get_secret_value(),
            transport=http_transport,  # type: ignore[arg-type]
        )
    if provider_name == "anthropic":
        return AnthropicModelProvider(
            base_url=config.anthropic_base_url,
            model_name=model,
            api_key=config.anthropic_api_key.get_secret_value(),
            transport=http_transport,  # type: ignore[arg-type]
        )
    if provider_name == "gemini":
        return GeminiModelProvider(
            base_url=config.gemini_base_url,
            model_name=model,
            api_key=config.gemini_api_key.get_secret_value(),
            transport=http_transport,  # type: ignore[arg-type]
        )
    raise ConfigError(f"unsupported model provider: {provider_name!r}")


def build_provider(
    config: SentinelConfig,
    provider_override: str | None = None,
    model_override: str | None = None,
    *,
    transport: object | None = None,
) -> ModelProvider:
    """Build the configured provider, or a ModelRouter when provider='router'."""
    name = provider_override or config.model_provider
    if name == "router":
        from pr_sentinel.providers.llm.router import ModelRouter

        def factory(target_provider: str, target_model: str) -> ModelProvider:
            return build_direct_provider(config, target_provider, target_model, transport=transport)

        targets = [
            config.model_routing.fast,
            config.model_routing.standard,
            config.model_routing.deep,
            config.model_routing.security,
            *config.model_routing.fallbacks,
        ]
        external = any(
            config.provider_is_external_egress(t.provider, t.model) for t in targets
        )
        return ModelRouter(
            config.model_routing,
            provider_factory=factory,
            is_external_egress=external,
        )
    return build_direct_provider(config, name, model_override, transport=transport)


__all__ = ["ModelProviderName", "build_direct_provider", "build_provider"]
