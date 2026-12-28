"""Configuration management, environment validation, and URL safety helpers."""

from __future__ import annotations

import ipaddress
import os
import re
from pathlib import Path
from typing import Literal
from urllib.parse import urlparse

import yaml
from pydantic import BaseModel, Field, SecretStr, ValidationError, field_validator, model_validator

from pr_sentinel.errors import ConfigError, SecurityPolicyError

ModelProviderName = Literal["mock", "ollama", "openai_compat", "anthropic", "gemini", "router"]
RouteRole = Literal["fast", "standard", "deep", "security"]
SeverityLevel = Literal["critical", "high", "medium", "low", "info"]

LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})


def is_loopback_url(url: str) -> bool:
    """Return True if URL points strictly to a local loopback address."""
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    if host in LOOPBACK_HOSTS:
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def validate_outbound_url(url: str, allowed_hosts: tuple[str, ...], *, allow_loopback: bool = True) -> str:
    """Validate an outbound HTTP(S) URL against SSRF/metadata blocks and host allowlists."""
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https"):
        raise SecurityPolicyError(f"unsupported URL scheme {parsed.scheme!r}; only http/https allowed")
    host = (parsed.hostname or "").lower()
    if not host:
        raise SecurityPolicyError(f"URL missing hostname: {url!r}")

    # Always block link-local / cloud metadata addresses (e.g. 169.254.169.254).
    try:
        ip = ipaddress.ip_address(host)
        if ip.is_link_local or ip.is_multicast or ip.is_unspecified:
            raise SecurityPolicyError(f"URL targets forbidden IP range: {host}")
        if ip.is_loopback and not allow_loopback:
            raise SecurityPolicyError(f"loopback URL disallowed by policy: {host}")
    except ValueError:
        # Hostname, not raw IP — check allowlist if configured.
        pass

    if allowed_hosts:
        normalized_allow = {h.strip().lower() for h in allowed_hosts if h.strip()}
        if host not in normalized_allow and not (allow_loopback and is_loopback_url(url)):
            raise SecurityPolicyError(
                f"host {host!r} is not in PR_SENTINEL_ALLOWED_HOSTS ({sorted(normalized_allow)})"
            )
    return url


class LimitsConfig(BaseModel):
    """Explicit, configurable resource and processing limits."""

    max_file_bytes: int = Field(default=262_144, ge=1_024, le=50_000_000)
    ast_max_bytes: int = Field(default=1_048_576, ge=4_096, le=20_000_000)
    parse_timeout_s: float = Field(default=2.0, gt=0.05, le=60.0)
    batch_token_budget: int = Field(default=6_000, ge=256, le=200_000)
    output_headroom_ratio: float = Field(default=0.30, ge=0.10, le=0.60)
    max_graph_hops: int = Field(default=2, ge=0, le=6)
    max_batches: int = Field(default=200, ge=1, le=5_000)
    provider_timeout_s: float = Field(default=120.0, gt=0.5, le=1_800.0)
    max_retries: int = Field(default=3, ge=0, le=8)
    circuit_breaker_threshold: int = Field(default=5, ge=1, le=50)
    run_timeout_s: float = Field(default=1_800.0, gt=1.0, le=28_800.0)
    scanner_timeout_s: float = Field(default=180.0, gt=1.0, le=1_800.0)
    max_inline_comments: int = Field(default=25, ge=0, le=200)


class ReviewPolicyConfig(BaseModel):
    """Configurable thresholds, exclusions, and suppression rules."""

    min_severity: SeverityLevel = "info"
    include_context_lines: bool = True
    exclude_patterns: list[str] = Field(default_factory=list)
    include_generated: bool = False
    suppressed_rules: list[str] = Field(default_factory=list)
    suppressed_paths: list[str] = Field(default_factory=list)
    max_findings: int = Field(default=200, ge=1, le=5_000)


AgentName = Literal["security", "bug_detection", "architecture", "performance", "test_quality"]
ALL_AGENTS: tuple[AgentName, ...] = (
    "security",
    "bug_detection",
    "architecture",
    "performance",
    "test_quality",
)


class ReviewIntelligenceConfig(BaseModel):
    """Phase 2 autonomous review: agents, investigation, fixes, memory, regressions, costs."""

    enabled: bool = True
    agents: list[AgentName] = Field(default_factory=lambda: list(ALL_AGENTS))
    max_parallel_agents: int = Field(default=3, ge=1, le=8)
    agent_timeout_s: float = Field(default=120.0, gt=1.0, le=1_800.0)
    investigation_max_depth: int = Field(default=2, ge=0, le=5)
    investigation_max_findings: int = Field(default=15, ge=0, le=100)
    investigation_token_budget: int = Field(default=4_000, ge=256, le=50_000)
    fix_generation_enabled: bool = True
    fix_max_proposals: int = Field(default=5, ge=0, le=25)
    fix_test_timeout_s: float = Field(default=60.0, gt=1.0, le=600.0)
    fix_isolated_copy_max_bytes: int = Field(default=25_000_000, ge=100_000, le=250_000_000)
    memory_enabled: bool = True
    memory_ttl_days: int = Field(default=90, ge=1, le=3_650)
    input_cost_per_1k_usd: float = Field(default=0.0, ge=0.0, le=1_000.0)
    output_cost_per_1k_usd: float = Field(default=0.0, ge=0.0, le=1_000.0)

    @field_validator("agents")
    @classmethod
    def _unique_agents(cls, value: list[AgentName]) -> list[AgentName]:
        seen: list[AgentName] = []
        for agent in value:
            if agent not in seen:
                seen.append(agent)
        return seen


class ModelRouteTarget(BaseModel):
    """One provider/model choice used by the intelligent model router."""

    provider: ModelProviderName = "ollama"
    model: str = "qwen2.5-coder:7b"

    @field_validator("model")
    @classmethod
    def _non_empty_route_model(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("route model cannot be empty")
        return value.strip()


class ModelRoutingConfig(BaseModel):
    """Role-based model selection, fallback chain, and retry policy."""

    fast: ModelRouteTarget = Field(default_factory=lambda: ModelRouteTarget(provider="ollama", model="qwen2.5-coder:7b"))
    standard: ModelRouteTarget = Field(default_factory=lambda: ModelRouteTarget(provider="ollama", model="qwen2.5-coder:7b"))
    deep: ModelRouteTarget = Field(default_factory=lambda: ModelRouteTarget(provider="ollama", model="qwen2.5-coder:14b"))
    security: ModelRouteTarget = Field(default_factory=lambda: ModelRouteTarget(provider="ollama", model="qwen2.5-coder:14b"))
    fallbacks: list[ModelRouteTarget] = Field(default_factory=list)
    retry_attempts: int = Field(default=1, ge=0, le=5)
    backoff_base_s: float = Field(default=0.5, ge=0.0, le=30.0)
    backoff_max_s: float = Field(default=8.0, ge=0.0, le=120.0)

    def route_for(self, role: str) -> ModelRouteTarget:
        """Resolve a logical role to its configured provider/model target."""
        mapping: dict[str, ModelRouteTarget] = {
            "fast": self.fast,
            "standard": self.standard,
            "deep": self.deep,
            "security": self.security,
        }
        return mapping.get(role, self.standard)


class PerformanceConfig(BaseModel):
    """Phase 3 performance, incremental review, caching, and queue settings."""

    cache_enabled: bool = True
    cache_ttl_days: int = Field(default=7, ge=1, le=365)
    parse_cache_enabled: bool = True
    parse_cache_max_entries: int = Field(default=512, ge=1, le=10_000)
    max_concurrent_jobs: int = Field(default=2, ge=1, le=16)


class CIPolicyConfig(BaseModel):
    """Policy used to map AI review findings to a separate CI review status."""

    block_on_critical: bool = True
    block_on_high: bool = True
    block_on_medium: bool = False
    block_on_partial: bool = True
DEFAULT_PROTECTED_PATHS: tuple[str, ...] = (
    ".github/workflows/**",
    ".github/actions/**",
    ".gitlab-ci.yml",
    "bitbucket-pipelines.yml",
    "SECURITY.md",
    "SECURITY-REQUIREMENTS.md",
    "THREAT-MODEL.md",
    "security/**",
    ".env",
    ".env.*",
    "**/*.pem",
    "**/*.key",
    "Dockerfile",
    "docker-compose*.yml",
)


class AutoFixConfig(BaseModel):
    """Configurable controls for the intelligent Auto-Fix Engine."""

    enabled: bool = True
    max_concurrency: int = Field(default=4, ge=1, le=16)
    max_regenerations: int = Field(default=2, ge=0, le=5)
    validation_timeout_s: float = Field(default=60.0, gt=1.0, le=600.0)
    enable_cache: bool = True
    allowed_paths: list[str] = Field(default_factory=list)
    protected_paths: list[str] = Field(default_factory=lambda: list(DEFAULT_PROTECTED_PATHS))
    rate_limit_rpm: int = Field(default=60, ge=1, le=6000)
    token_cost_input_per_1k: float = Field(default=0.0, ge=0.0, le=100.0)
    token_cost_output_per_1k: float = Field(default=0.0, ge=0.0, le=100.0)


class AutonomousConfig(BaseModel):
    """Configurable controls for Phase 5 Autonomous Repository Intelligence."""

    enabled: bool = True
    max_concurrency: int = Field(default=4, ge=1, le=16)
    task_timeout_s: float = Field(default=90.0, gt=0.5, le=600.0)
    max_retries: int = Field(default=2, ge=0, le=5)
    max_index_files: int = Field(default=2_000, ge=10, le=50_000)
    max_index_file_bytes: int = Field(default=262_144, ge=1_024, le=10_000_000)
    fast_model_provider: str = ""
    fast_model_name: str = ""
    reasoning_model_provider: str = ""
    reasoning_model_name: str = ""
    schedule_interval_s: float = Field(default=0.0, ge=0.0, le=86_400.0)
    auto_publish_comments: bool = False
    cost_fast_in_per_1k: float = Field(default=0.0, ge=0.0, le=100.0)
    cost_fast_out_per_1k: float = Field(default=0.0, ge=0.0, le=100.0)
    cost_reasoning_in_per_1k: float = Field(default=0.0, ge=0.0, le=100.0)
    cost_reasoning_out_per_1k: float = Field(default=0.0, ge=0.0, le=100.0)
    priority_path_weights: dict[str, float] = Field(
        default_factory=lambda: {
            "auth": 1.35,
            "security": 1.4,
            "payment": 1.45,
            "billing": 1.35,
            "crypto": 1.4,
            "db": 1.2,
            "migrations": 1.25,
            "api": 1.15,
            "server": 1.15,
        }
    )
    priority_severity_weights: dict[str, float] = Field(
        default_factory=lambda: {
            "critical": 45.0,
            "high": 32.0,
            "medium": 20.0,
            "low": 10.0,
            "info": 4.0,
        }
    )
    custom_priority_rules: list[dict[str, object]] = Field(default_factory=list)


class SentinelConfig(BaseModel):
    """Top-level validated PR Sentinel configuration."""

    model_provider: ModelProviderName = "ollama"
    model_name: str = "qwen2.5-coder:7b"
    ollama_base_url: str = "http://127.0.0.1:11434"
    openai_compat_base_url: str = ""
    openai_compat_api_key: SecretStr = SecretStr("")
    anthropic_base_url: str = "https://api.anthropic.com"
    anthropic_api_key: SecretStr = SecretStr("")
    gemini_base_url: str = "https://generativelanguage.googleapis.com"
    gemini_api_key: SecretStr = SecretStr("")
    model_routing: ModelRoutingConfig = Field(default_factory=ModelRoutingConfig)
    offline: bool = True

    db_path: Path = Path(".pr-sentinel/state.db")
    retention_days: int = Field(default=30, ge=1, le=3_650)
    allow_clone_fallback: bool = False
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"

    github_token: SecretStr = SecretStr("")
    github_api_url: str = "https://api.github.com"
    github_webhook_secret: SecretStr = SecretStr("")

    gitlab_token: SecretStr = SecretStr("")
    gitlab_api_url: str = "https://gitlab.com/api/v4"
    gitlab_webhook_token: SecretStr = SecretStr("")

    bitbucket_token: SecretStr = SecretStr("")
    bitbucket_api_url: str = "https://api.bitbucket.org/2.0"
    bitbucket_webhook_secret: SecretStr = SecretStr("")

    server_host: str = "127.0.0.1"
    server_port: int = Field(default=8088, ge=1, le=65535)
    server_api_token: SecretStr = SecretStr("")
    allowed_hosts: tuple[str, ...] = (
        "github.com",
        "api.github.com",
        "gitlab.com",
        "bitbucket.org",
        "api.bitbucket.org",
        "127.0.0.1",
        "localhost",
    )

    limits: LimitsConfig = Field(default_factory=LimitsConfig)
    policy: ReviewPolicyConfig = Field(default_factory=ReviewPolicyConfig)
    intelligence: ReviewIntelligenceConfig = Field(default_factory=ReviewIntelligenceConfig)
    performance: PerformanceConfig = Field(default_factory=PerformanceConfig)
    ci_policy: CIPolicyConfig = Field(default_factory=CIPolicyConfig)
    autofix: AutoFixConfig = Field(default_factory=AutoFixConfig)
    autonomous: AutonomousConfig = Field(default_factory=AutonomousConfig)

    @field_validator("model_name")
    @classmethod
    def _non_empty_model(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("model_name cannot be empty")
        return value.strip()

    @model_validator(mode="after")
    def _validate_model_endpoints(self) -> SentinelConfig:
        """Reject unsafe model endpoint schemes and link-local/metadata targets at load time."""
        try:
            validate_outbound_url(self.ollama_base_url, ())
            if self.openai_compat_base_url.strip():
                validate_outbound_url(self.openai_compat_base_url, ())
            validate_outbound_url(self.anthropic_base_url, ())
            validate_outbound_url(self.gemini_base_url, ())
        except SecurityPolicyError as exc:
            raise ValueError(str(exc)) from exc
        return self

    def provider_is_external_egress(self, provider: ModelProviderName, model_name: str = "") -> bool:
        """True if a provider/model endpoint leaves localhost loopback."""
        del model_name
        if provider == "mock":
            return False
        if provider == "ollama":
            return not is_loopback_url(self.ollama_base_url)
        if provider == "openai_compat":
            return not self.openai_compat_base_url or not is_loopback_url(self.openai_compat_base_url)
        if provider in ("anthropic", "gemini"):
            return True
        if provider == "router":
            targets = [
                self.model_routing.fast,
                self.model_routing.standard,
                self.model_routing.deep,
                self.model_routing.security,
                *self.model_routing.fallbacks,
            ]
            return any(self.provider_is_external_egress(t.provider, t.model) for t in targets)
        return True

    def model_is_external_egress(self) -> bool:
        """True if the active model endpoint leaves localhost loopback."""
        return self.provider_is_external_egress(self.model_provider, self.model_name)

    def assert_offline_safe(self) -> None:
        """Fail closed when offline mode is requested with an external model endpoint."""
        if self.offline and self.model_is_external_egress():
            raise SecurityPolicyError(
                f"offline mode forbids external model endpoint for provider {self.model_provider!r}. "
                "Use provider='ollama' on loopback, provider='mock', or explicitly disable offline mode."
            )

    def safe_summary(self) -> dict[str, object]:
        """Return a redacted summary safe for API responses and logs."""
        return {
            "model_provider": self.model_provider,
            "model_name": self.model_name,
            "ollama_base_url": self.ollama_base_url,
            "openai_compat_configured": bool(self.openai_compat_base_url),
            "openai_compat_api_key_set": bool(self.openai_compat_api_key.get_secret_value()),
            "anthropic_api_key_set": bool(self.anthropic_api_key.get_secret_value()),
            "gemini_api_key_set": bool(self.gemini_api_key.get_secret_value()),
            "model_routing": self.model_routing.model_dump(),
            "offline": self.offline,
            "model_is_external_egress": self.model_is_external_egress(),
            "db_path": str(self.db_path),
            "retention_days": self.retention_days,
            "allow_clone_fallback": self.allow_clone_fallback,
            "github_token_set": bool(self.github_token.get_secret_value()),
            "gitlab_token_set": bool(self.gitlab_token.get_secret_value()),
            "bitbucket_token_set": bool(self.bitbucket_token.get_secret_value()),
            "server_api_token_set": bool(self.server_api_token.get_secret_value()),
            "limits": self.limits.model_dump(),
            "policy": self.policy.model_dump(),
            "intelligence": self.intelligence.model_dump(),
            "performance": self.performance.model_dump(),
            "ci_policy": self.ci_policy.model_dump(),
            "autofix": self.autofix.model_dump(),
            "autonomous": self.autonomous.model_dump(),
        }


def _parse_bool(raw: str, name: str) -> bool:
    norm = raw.strip().lower()
    if norm in ("1", "true", "yes", "on"):
        return True
    if norm in ("0", "false", "no", "off"):
        return False
    raise ConfigError(f"invalid boolean for {name}: {raw!r} (expected true/false)")


_DOTENV_KEY_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def _parse_dotenv(path: Path) -> dict[str, str]:
    """Parse a minimal KEY=VALUE `.env` file (no interpolation, no command execution)."""
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise ConfigError(f"failed to read .env file {path}: {exc}") from exc
    values: dict[str, str] = {}
    for raw_line in text.splitlines():
        line = raw_line.strip().lstrip("\ufeff")
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[len("export ") :].strip()
        if "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        if not _DOTENV_KEY_RE.match(key):
            continue
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
            value = value[1:-1]
        values[key] = value
    return values


def load_config(config_file: Path | None = None, env: dict[str, str] | None = None) -> SentinelConfig:
    """Load config from optional `.env`, YAML file, and PR_SENTINEL_* environment variables."""
    source_env = dict(os.environ if env is None else env)
    if env is None:
        dotenv_path = (config_file.parent if config_file is not None else Path.cwd()) / ".env"
        if dotenv_path.is_file():
            for key, value in _parse_dotenv(dotenv_path).items():
                source_env.setdefault(key, value)
    data: dict[str, object] = {}

    if config_file is not None:
        if not config_file.is_file():
            raise ConfigError(f"configuration file not found: {config_file}")
        try:
            loaded = yaml.safe_load(config_file.read_text(encoding="utf-8"))
        except (OSError, yaml.YAMLError) as exc:
            raise ConfigError(f"failed to read configuration file {config_file}: {exc}") from exc
        if loaded is None:
            loaded = {}
        if not isinstance(loaded, dict):
            raise ConfigError(f"configuration file must be a YAML mapping: {config_file}")
        data.update(loaded)

    str_keys = {
        "PR_SENTINEL_MODEL_PROVIDER": "model_provider",
        "PR_SENTINEL_MODEL_NAME": "model_name",
        "PR_SENTINEL_OLLAMA_BASE_URL": "ollama_base_url",
        "PR_SENTINEL_OPENAI_COMPAT_BASE_URL": "openai_compat_base_url",
        "PR_SENTINEL_OPENAI_COMPAT_API_KEY": "openai_compat_api_key",
        "PR_SENTINEL_ANTHROPIC_BASE_URL": "anthropic_base_url",
        "PR_SENTINEL_ANTHROPIC_API_KEY": "anthropic_api_key",
        "PR_SENTINEL_GEMINI_BASE_URL": "gemini_base_url",
        "PR_SENTINEL_GEMINI_API_KEY": "gemini_api_key",
        "PR_SENTINEL_DB_PATH": "db_path",
        "PR_SENTINEL_LOG_LEVEL": "log_level",
        "PR_SENTINEL_GITHUB_TOKEN": "github_token",
        "PR_SENTINEL_GITHUB_API_URL": "github_api_url",
        "PR_SENTINEL_GITHUB_WEBHOOK_SECRET": "github_webhook_secret",
        "PR_SENTINEL_GITLAB_TOKEN": "gitlab_token",
        "PR_SENTINEL_GITLAB_API_URL": "gitlab_api_url",
        "PR_SENTINEL_GITLAB_WEBHOOK_TOKEN": "gitlab_webhook_token",
        "PR_SENTINEL_BITBUCKET_TOKEN": "bitbucket_token",
        "PR_SENTINEL_BITBUCKET_API_URL": "bitbucket_api_url",
        "PR_SENTINEL_BITBUCKET_WEBHOOK_SECRET": "bitbucket_webhook_secret",
        "PR_SENTINEL_SERVER_HOST": "server_host",
        "PR_SENTINEL_SERVER_API_TOKEN": "server_api_token",
    }
    for env_name, field_name in str_keys.items():
        if env_name in source_env and source_env[env_name] != "":
            data[field_name] = source_env[env_name]

    if "PR_SENTINEL_OFFLINE" in source_env:
        data["offline"] = _parse_bool(source_env["PR_SENTINEL_OFFLINE"], "PR_SENTINEL_OFFLINE")
    if "PR_SENTINEL_ALLOW_CLONE_FALLBACK" in source_env:
        data["allow_clone_fallback"] = _parse_bool(
            source_env["PR_SENTINEL_ALLOW_CLONE_FALLBACK"], "PR_SENTINEL_ALLOW_CLONE_FALLBACK"
        )
    if "PR_SENTINEL_ALLOWED_HOSTS" in source_env:
        data["allowed_hosts"] = tuple(
            h.strip() for h in source_env["PR_SENTINEL_ALLOWED_HOSTS"].split(",") if h.strip()
        )
    for env_name, field_name in (
        ("PR_SENTINEL_RETENTION_DAYS", "retention_days"),
        ("PR_SENTINEL_SERVER_PORT", "server_port"),
    ):
        if env_name in source_env and source_env[env_name].strip():
            data[field_name] = source_env[env_name].strip()

    limits_data: dict[str, object] = {}
    existing_limits = data.get("limits")
    if isinstance(existing_limits, dict):
        limits_data.update(existing_limits)
    limit_env_map = {
        "PR_SENTINEL_MAX_FILE_BYTES": "max_file_bytes",
        "PR_SENTINEL_AST_MAX_BYTES": "ast_max_bytes",
        "PR_SENTINEL_PARSE_TIMEOUT_S": "parse_timeout_s",
        "PR_SENTINEL_BATCH_TOKEN_BUDGET": "batch_token_budget",
        "PR_SENTINEL_PROVIDER_TIMEOUT_S": "provider_timeout_s",
        "PR_SENTINEL_MAX_RETRIES": "max_retries",
        "PR_SENTINEL_CIRCUIT_BREAKER_THRESHOLD": "circuit_breaker_threshold",
        "PR_SENTINEL_RUN_TIMEOUT_S": "run_timeout_s",
        "PR_SENTINEL_SCANNER_TIMEOUT_S": "scanner_timeout_s",
    }
    for env_name, field_name in limit_env_map.items():
        if env_name in source_env and source_env[env_name].strip():
            limits_data[field_name] = source_env[env_name].strip()
    if limits_data:
        data["limits"] = limits_data

    intel_data: dict[str, object] = {}
    existing_intel = data.get("intelligence")
    if isinstance(existing_intel, dict):
        intel_data.update(existing_intel)
    for env_name in ("PR_SENTINEL_MULTI_AGENT", "PR_SENTINEL_FIX_GENERATION", "PR_SENTINEL_MEMORY_ENABLED"):
        if env_name in source_env and source_env[env_name].strip():
            field = {
                "PR_SENTINEL_MULTI_AGENT": "enabled",
                "PR_SENTINEL_FIX_GENERATION": "fix_generation_enabled",
                "PR_SENTINEL_MEMORY_ENABLED": "memory_enabled",
            }[env_name]
            intel_data[field] = _parse_bool(source_env[env_name], env_name)
    intel_limit_env_map = {
        "PR_SENTINEL_MAX_PARALLEL_AGENTS": "max_parallel_agents",
        "PR_SENTINEL_AGENT_TIMEOUT_S": "agent_timeout_s",
        "PR_SENTINEL_INVESTIGATION_MAX_DEPTH": "investigation_max_depth",
        "PR_SENTINEL_INVESTIGATION_MAX_FINDINGS": "investigation_max_findings",
        "PR_SENTINEL_INVESTIGATION_TOKEN_BUDGET": "investigation_token_budget",
        "PR_SENTINEL_FIX_MAX_PROPOSALS": "fix_max_proposals",
        "PR_SENTINEL_FIX_TEST_TIMEOUT_S": "fix_test_timeout_s",
        "PR_SENTINEL_MEMORY_TTL_DAYS": "memory_ttl_days",
        "PR_SENTINEL_INPUT_COST_PER_1K_USD": "input_cost_per_1k_usd",
        "PR_SENTINEL_OUTPUT_COST_PER_1K_USD": "output_cost_per_1k_usd",
    }
    for env_name, field in intel_limit_env_map.items():
        if env_name in source_env and source_env[env_name].strip():
            intel_data[field] = source_env[env_name].strip()
    if "PR_SENTINEL_REVIEW_AGENTS" in source_env and source_env["PR_SENTINEL_REVIEW_AGENTS"].strip():
        intel_data["agents"] = [
            a.strip() for a in source_env["PR_SENTINEL_REVIEW_AGENTS"].split(",") if a.strip()
        ]
    if intel_data:
        data["intelligence"] = intel_data

    perf_data: dict[str, object] = {}
    existing_perf = data.get("performance")
    if isinstance(existing_perf, dict):
        perf_data.update(existing_perf)
    for env_name, field in (
        ("PR_SENTINEL_CACHE_ENABLED", "cache_enabled"),
        ("PR_SENTINEL_PARSE_CACHE_ENABLED", "parse_cache_enabled"),
    ):
        if env_name in source_env and source_env[env_name].strip():
            perf_data[field] = _parse_bool(source_env[env_name], env_name)
    for env_name, field in (
        ("PR_SENTINEL_CACHE_TTL_DAYS", "cache_ttl_days"),
        ("PR_SENTINEL_PARSE_CACHE_MAX_ENTRIES", "parse_cache_max_entries"),
        ("PR_SENTINEL_MAX_CONCURRENT_JOBS", "max_concurrent_jobs"),
    ):
        if env_name in source_env and source_env[env_name].strip():
            perf_data[field] = source_env[env_name].strip()
    if perf_data:
        data["performance"] = perf_data

    route_data: dict[str, object] = {}
    existing_route = data.get("model_routing")
    if isinstance(existing_route, dict):
        route_data.update(existing_route)
    for env_name, field in (
        ("PR_SENTINEL_ROUTER_FAST", "fast"),
        ("PR_SENTINEL_ROUTER_STANDARD", "standard"),
        ("PR_SENTINEL_ROUTER_DEEP", "deep"),
        ("PR_SENTINEL_ROUTER_SECURITY", "security"),
    ):
        raw_route = source_env.get(env_name, "").strip()
        if raw_route:
            if ":" not in raw_route:
                raise ConfigError(f"invalid route for {env_name}: expected provider:model")
            provider, model = raw_route.split(":", 1)
            route_data[field] = {"provider": provider.strip(), "model": model.strip()}
    if source_env.get("PR_SENTINEL_ROUTER_FALLBACKS", "").strip():
        fallbacks = []
        for item in source_env["PR_SENTINEL_ROUTER_FALLBACKS"].split(","):
            item = item.strip()
            if not item:
                continue
            if ":" not in item:
                raise ConfigError("invalid PR_SENTINEL_ROUTER_FALLBACKS entry: expected provider:model")
            provider, model = item.split(":", 1)
            fallbacks.append({"provider": provider.strip(), "model": model.strip()})
        route_data["fallbacks"] = fallbacks
    for env_name, field in (
        ("PR_SENTINEL_ROUTER_RETRY_ATTEMPTS", "retry_attempts"),
        ("PR_SENTINEL_ROUTER_BACKOFF_BASE_S", "backoff_base_s"),
        ("PR_SENTINEL_ROUTER_BACKOFF_MAX_S", "backoff_max_s"),
    ):
        if env_name in source_env and source_env[env_name].strip():
            route_data[field] = source_env[env_name].strip()
    if route_data:
        data["model_routing"] = route_data

    ci_data: dict[str, object] = {}
    existing_ci = data.get("ci_policy")
    if isinstance(existing_ci, dict):
        ci_data.update(existing_ci)
    for env_name, field in (
        ("PR_SENTINEL_CI_BLOCK_ON_CRITICAL", "block_on_critical"),
        ("PR_SENTINEL_CI_BLOCK_ON_HIGH", "block_on_high"),
        ("PR_SENTINEL_CI_BLOCK_ON_MEDIUM", "block_on_medium"),
        ("PR_SENTINEL_CI_BLOCK_ON_PARTIAL", "block_on_partial"),
    ):
        if env_name in source_env and source_env[env_name].strip():
            ci_data[field] = _parse_bool(source_env[env_name], env_name)
    if ci_data:
        data["ci_policy"] = ci_data
    autofix_data: dict[str, object] = {}
    existing_af = data.get("autofix")
    if isinstance(existing_af, dict):
        autofix_data.update(existing_af)
    if "PR_SENTINEL_AUTOFIX_ENABLED" in source_env:
        autofix_data["enabled"] = _parse_bool(source_env["PR_SENTINEL_AUTOFIX_ENABLED"], "PR_SENTINEL_AUTOFIX_ENABLED")
    if "PR_SENTINEL_AUTOFIX_ENABLE_CACHE" in source_env:
        autofix_data["enable_cache"] = _parse_bool(
            source_env["PR_SENTINEL_AUTOFIX_ENABLE_CACHE"], "PR_SENTINEL_AUTOFIX_ENABLE_CACHE"
        )
    for env_name, field_name in (
        ("PR_SENTINEL_AUTOFIX_MAX_CONCURRENCY", "max_concurrency"),
        ("PR_SENTINEL_AUTOFIX_MAX_REGENERATIONS", "max_regenerations"),
        ("PR_SENTINEL_AUTOFIX_VALIDATION_TIMEOUT_S", "validation_timeout_s"),
        ("PR_SENTINEL_AUTOFIX_RATE_LIMIT_RPM", "rate_limit_rpm"),
        ("PR_SENTINEL_AUTOFIX_COST_IN_PER_1K", "token_cost_input_per_1k"),
        ("PR_SENTINEL_AUTOFIX_COST_OUT_PER_1K", "token_cost_output_per_1k"),
    ):
        if env_name in source_env and source_env[env_name].strip():
            autofix_data[field_name] = source_env[env_name].strip()
    if "PR_SENTINEL_AUTOFIX_ALLOWED_PATHS" in source_env and source_env["PR_SENTINEL_AUTOFIX_ALLOWED_PATHS"].strip():
        autofix_data["allowed_paths"] = [
            p.strip() for p in source_env["PR_SENTINEL_AUTOFIX_ALLOWED_PATHS"].split(",") if p.strip()
        ]
    if autofix_data:
        data["autofix"] = autofix_data

    auto_data: dict[str, object] = {}
    existing_auto = data.get("autonomous")
    if isinstance(existing_auto, dict):
        auto_data.update(existing_auto)
    if "PR_SENTINEL_AUTONOMOUS_ENABLED" in source_env:
        auto_data["enabled"] = _parse_bool(
            source_env["PR_SENTINEL_AUTONOMOUS_ENABLED"], "PR_SENTINEL_AUTONOMOUS_ENABLED"
        )
    if "PR_SENTINEL_AUTONOMOUS_AUTO_PUBLISH" in source_env:
        auto_data["auto_publish_comments"] = _parse_bool(
            source_env["PR_SENTINEL_AUTONOMOUS_AUTO_PUBLISH"], "PR_SENTINEL_AUTONOMOUS_AUTO_PUBLISH"
        )
    for env_name, field_name in (
        ("PR_SENTINEL_AUTONOMOUS_MAX_CONCURRENCY", "max_concurrency"),
        ("PR_SENTINEL_AUTONOMOUS_TASK_TIMEOUT_S", "task_timeout_s"),
        ("PR_SENTINEL_AUTONOMOUS_MAX_RETRIES", "max_retries"),
        ("PR_SENTINEL_AUTONOMOUS_SCHEDULE_INTERVAL_S", "schedule_interval_s"),
        ("PR_SENTINEL_AUTONOMOUS_FAST_PROVIDER", "fast_model_provider"),
        ("PR_SENTINEL_AUTONOMOUS_FAST_MODEL", "fast_model_name"),
        ("PR_SENTINEL_AUTONOMOUS_REASONING_PROVIDER", "reasoning_model_provider"),
        ("PR_SENTINEL_AUTONOMOUS_REASONING_MODEL", "reasoning_model_name"),
    ):
        if env_name in source_env and source_env[env_name].strip():
            auto_data[field_name] = source_env[env_name].strip()
    if auto_data:
        data["autonomous"] = auto_data

    try:
        return SentinelConfig.model_validate(data)
    except ValidationError as exc:
        messages = []
        for err in exc.errors():
            loc = ".".join(str(part) for part in err["loc"])
            messages.append(f"{loc}: {err['msg']}")
        raise ConfigError("invalid PR Sentinel configuration:\n  - " + "\n  - ".join(messages)) from exc
