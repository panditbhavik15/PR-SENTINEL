"""Typed domain errors for PR Sentinel."""

from __future__ import annotations


class SentinelError(Exception):
    """Base error for all PR Sentinel failures."""

    code: str = "SENTINEL_ERROR"
    retryable: bool = False

    def __init__(self, message: str, *, code: str | None = None, retryable: bool | None = None) -> None:
        super().__init__(message)
        if code is not None:
            self.code = code
        if retryable is not None:
            self.retryable = retryable


class ConfigError(SentinelError):
    """Invalid or incomplete configuration."""

    code = "CONFIG_ERROR"


class SecurityPolicyError(SentinelError):
    """Blocked by privacy, offline-egress, path-containment, or SSRF guardrails."""

    code = "SECURITY_POLICY_ERROR"


class DiffParseError(SentinelError):
    """Malformed or unsafe unified diff payload."""

    code = "DIFF_PARSE_ERROR"


class ProviderError(SentinelError):
    """Transient or permanent failure from a Git or model provider."""

    code = "PROVIDER_ERROR"


class ProviderLimitError(ProviderError):
    """Upstream API pagination/size/diff ceiling reached (triggers clone fallback if enabled)."""

    code = "PROVIDER_LIMIT_EXCEEDED"
    retryable = False


class ProviderRateLimitError(ProviderError):
    """Upstream provider returned HTTP 429 / rate-limit response."""

    code = "PROVIDER_RATE_LIMITED"
    retryable = True

    def __init__(self, message: str, *, retry_after_s: float | None = None) -> None:
        super().__init__(message)
        self.retry_after_s = retry_after_s


class ProviderAuthError(ProviderError):
    """Authentication or authorization failure (401/403)."""

    code = "PROVIDER_AUTH_ERROR"
    retryable = False


class ModelUnavailableError(ProviderError):
    """Configured model endpoint or tag is unreachable / missing."""

    code = "MODEL_UNAVAILABLE"
    retryable = True


class ModelTimeoutError(ProviderError):
    """Configured model exceeded per-batch timeout."""

    code = "MODEL_TIMEOUT"
    retryable = True


class ModelOutputError(ProviderError):
    """Model returned malformed JSON or output violating finding schema."""

    code = "MODEL_OUTPUT_INVALID"
    retryable = False


class StorageError(SentinelError):
    """Database/checkpoint persistence failure."""

    code = "STORAGE_ERROR"


class ScannerError(SentinelError):
    """Deterministic security scanner execution or parse failure."""

    code = "SCANNER_ERROR"


class AutoFixError(SentinelError):
    """Auto-fix generation, validation, or application failure."""

    code = "AUTOFIX_ERROR"


class PatchValidationError(AutoFixError):
    """Generated patch failed syntax, lint, type, test, or security validation."""

    code = "PATCH_VALIDATION_ERROR"


class AutonomousError(SentinelError):
    """Autonomous monitoring, indexing, or multi-agent workflow failure."""

    code = "AUTONOMOUS_ERROR"
