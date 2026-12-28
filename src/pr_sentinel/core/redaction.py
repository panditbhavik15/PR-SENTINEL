"""Secret redaction and outbound markdown sanitization utilities."""

from __future__ import annotations

import re

# Patterns cover common credential shapes without containing any real tokens.
_SECRET_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("private_key_block", re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z0-9 ]*PRIVATE KEY-----")),
    ("github_token", re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{22,})\b")),
    ("gitlab_token", re.compile(r"\bglpat-[A-Za-z0-9_\-]{16,}\b")),
    ("aws_access_key", re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b")),
    ("openai_like_key", re.compile(r"\bsk-[A-Za-z0-9_\-]{20,}\b")),
    ("slack_token", re.compile(r"\bxox[baprs]-[A-Za-z0-9\-]{16,}\b")),
    ("jwt", re.compile(r"\beyJ[A-Za-z0-9_\-]{10,}\.eyJ[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}\b")),
    (
        "generic_assignment",
        re.compile(
            r"(?i)(\b(?:api[_-]?key|secret|token|password|passwd|webhook[_-]?secret)\b\s*[:=]\s*['\"])([^'\"]{8,})(['\"])"
        ),
    ),
    ("bearer_header", re.compile(r"(?i)(Bearer\s+)([A-Za-z0-9._\-]{16,})")),
)

_MARKDOWN_IMAGE_RE = re.compile(r"!\[([^\]]*)\]\(([^)]+)\)")
_DANGEROUS_LINK_RE = re.compile(r"\[([^\]]+)\]\(\s*(?:javascript|data|vbscript):[^)]*\)", re.IGNORECASE)


def redact_secrets(text: str) -> str:
    """Mask suspected credential/token values while preserving surrounding structure."""
    if not text:
        return text
    redacted = text
    for name, pattern in _SECRET_PATTERNS:
        if name == "generic_assignment":
            redacted = pattern.sub(r"\1[REDACTED]\3", redacted)
        elif name == "bearer_header":
            redacted = pattern.sub(r"\1[REDACTED]", redacted)
        else:
            redacted = pattern.sub(f"[REDACTED:{name}]", redacted)
    return redacted


def sanitize_outbound_markdown(text: str) -> str:
    """Prevent markdown image exfiltration pixels and dangerous URI schemes in PR comments."""
    if not text:
        return text
    sanitized = _MARKDOWN_IMAGE_RE.sub(r"[image removed: \1]", text)
    sanitized = _DANGEROUS_LINK_RE.sub(r"\1", sanitized)
    return redact_secrets(sanitized)


def redact_value(value: object) -> object:
    """Recursively redact secrets inside nested structured log/audit values."""
    if isinstance(value, str):
        return redact_secrets(value)
    if isinstance(value, dict):
        return {str(k): redact_value(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [redact_value(item) for item in value]
    return value
