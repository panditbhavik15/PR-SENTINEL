"""Security guardrails for auto-fix path permissions, sandboxing, and patch safety."""

from __future__ import annotations

import fnmatch
import os
import re
from collections.abc import Mapping
from pathlib import Path

from pr_sentinel.core.diff_normalizer import sanitize_repo_path
from pr_sentinel.core.redaction import redact_secrets
from pr_sentinel.errors import SecurityPolicyError
from pr_sentinel.security.prompt_guard import detect_prompt_injection_signals, neutralize_delimiters

_SECRET_ENV_RE = re.compile(
    r"(?i)(?:^PR_SENTINEL_|_TOKEN$|_KEY$|_SECRET$|_PASSWORD$|^AWS_|^GITHUB_|^GITLAB_|^BITBUCKET_|^OPENAI_|^ANTHROPIC_|^AZURE_|^GCP_|^GOOGLE_)"
)
_SAFE_ENV_KEYS = frozenset(
    {
        "PATH",
        "PATHEXT",
        "SYSTEMROOT",
        "COMSPEC",
        "TEMP",
        "TMP",
        "TMPDIR",
        "HOME",
        "USERPROFILE",
        "LANG",
        "LC_ALL",
        "PYTHONIOENCODING",
        "PYTHONPATH",
        "VIRTUAL_ENV",
    }
)
_DANGEROUS_ADDED_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("hardcoded_aws_key", re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b")),
    ("hardcoded_token", re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{22,}|glpat-[A-Za-z0-9_\-]{16,}|sk-[A-Za-z0-9_\-]{20,})\b")),
    ("private_key", re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----")),
    ("shell_true_introduced", re.compile(r"subprocess\.(?:run|Popen|call)\([^)]*shell\s*=\s*True")),
    ("unsafe_yaml_load", re.compile(r"\byaml\.load\s*\((?![^)]*SafeLoader)")),
    ("unsafe_eval_exec", re.compile(r"(?<!literal_)\b(?:eval|exec)\s*\(")),
    ("disabled_tls_verify", re.compile(r"\bverify\s*=\s*False\b")),
)


def _matches_any(rel_posix: str, patterns: list[str] | tuple[str, ...]) -> bool:
    for raw_pat in patterns:
        pat = raw_pat.replace("\\", "/")
        while pat.startswith("./"):
            pat = pat[2:]
        pat = pat.lstrip("/")
        if not pat:
            continue
        if fnmatch.fnmatch(rel_posix, pat):
            return True
        if pat.endswith("/**") and rel_posix.startswith(pat[:-2]):
            return True
    return False


def validate_fix_path(
    rel_path: str,
    workspace: Path,
    *,
    allowed_paths: list[str] | None = None,
    protected_paths: list[str] | tuple[str, ...] = (),
    allow_protected: bool = False,
) -> Path:
    """Validate containment, symlink safety, allowlist, and protected-file policy."""
    normalized = sanitize_repo_path(rel_path)
    if normalized.startswith("../") or normalized == ".." or "/../" in normalized:
        raise SecurityPolicyError(f"path traversal denied: {rel_path!r}")

    root = workspace.resolve()
    candidate = (root / normalized).resolve()
    try:
        candidate.relative_to(root)
    except ValueError as exc:
        raise SecurityPolicyError(f"path escapes workspace root (traversal or symlink): {rel_path!r}") from exc

    if allowed_paths and not _matches_any(normalized, allowed_paths):
        raise SecurityPolicyError(
            f"file {normalized!r} is outside configured auto-fix allowed_paths {allowed_paths}"
        )
    if protected_paths and _matches_any(normalized, protected_paths) and not allow_protected:
        raise SecurityPolicyError(
            f"file {normalized!r} is protected (CI workflow, security policy, or secret); explicit approval required"
        )
    return candidate


def build_sandbox_env(extra: Mapping[str, str] | None = None, *, base_env: Mapping[str, str] | None = None) -> dict[str, str]:
    """Return a minimal subprocess environment with secrets/tokens stripped."""
    source = os.environ if base_env is None else base_env
    clean: dict[str, str] = {}
    for k, v in source.items():
        ku = k.upper()
        if _SECRET_ENV_RE.search(ku):
            continue
        if ku in _SAFE_ENV_KEYS:
            clean[k] = v
    clean["PYTHONDONTWRITEBYTECODE"] = "1"
    clean["PYTHONNOUSERSITE"] = "1"
    clean["PR_SENTINEL_SANDBOX"] = "1"
    if extra:
        for k, v in extra.items():
            if not _SECRET_ENV_RE.search(k.upper()):
                clean[k] = v
    return clean


def check_patch_safety(unified_diff: str) -> list[str]:
    """Inspect added diff lines for newly introduced secrets or dangerous patterns."""
    issues: list[str] = []
    for line in unified_diff.splitlines():
        if not line.startswith("+") or line.startswith("+++"):
            continue
        content = line[1:]
        for label, pattern in _DANGEROUS_ADDED_PATTERNS:
            if pattern.search(content):
                issues.append(f"added line introduces {label}: {redact_secrets(content.strip())[:120]}")
    return issues


def sanitize_untrusted_code_for_fix(text: str) -> tuple[str, list[str]]:
    """Neutralize delimiter breakouts, redact secrets, and flag injection phrases."""
    signals = detect_prompt_injection_signals(text)
    safe = neutralize_delimiters(redact_secrets(text))
    safe = safe.replace("</target_file_content>", "[escaped-target-tag]")
    safe = safe.replace("<target_file_content>", "[escaped-target-tag]")
    return safe, signals
