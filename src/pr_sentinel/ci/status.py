"""Map PR-SENTINEL findings to an independent AI review status (never override CI)."""

from __future__ import annotations

import httpx
from pydantic import BaseModel, Field

from pr_sentinel.config import CIPolicyConfig, validate_outbound_url
from pr_sentinel.core.models import FindingStatus, ReviewResult
from pr_sentinel.errors import ProviderAuthError, ProviderError, ProviderRateLimitError
from pr_sentinel.providers.git.base import parse_json_object

AI_REVIEW_CONTEXT = "pr-sentinel/ai-review"
_FAILED_CI_CONCLUSIONS = frozenset({"failure", "cancelled", "timed_out", "action_required", "startup_failure"})


class CIStatusDecision(BaseModel):
    """Commit-status payload for the dedicated AI review context."""

    context: str = AI_REVIEW_CONTEXT
    state: str
    description: str = Field(max_length=140)
    quality_gate_passed: bool = False
    ci_conclusion: str | None = None
    blocking_findings: int = 0


def map_review_to_ci_status(
    result: ReviewResult,
    policy: CIPolicyConfig | None = None,
    *,
    ci_conclusion: str | None = None,
) -> CIStatusDecision:
    """Produce a separate AI review status and never pass when CI failed or is incomplete."""
    active = policy or CIPolicyConfig()
    normalized_ci = ci_conclusion.strip().lower() if ci_conclusion else None

    if normalized_ci in _FAILED_CI_CONCLUSIONS:
        return CIStatusDecision(
            state="failure",
            description="CI checks failed; AI review cannot mark the build as passing.",
            ci_conclusion=normalized_ci,
        )
    if normalized_ci and normalized_ci not in ("success", "neutral", "skipped"):
        return CIStatusDecision(
            state="pending",
            description="CI checks have not completed yet; AI review status is separate.",
            ci_conclusion=normalized_ci,
        )

    blocking = 0
    active_findings = [f for f in result.findings if f.status != FindingStatus.FALSE_POSITIVE]
    for finding in active_findings:
        if finding.severity == "critical" and active.block_on_critical:
            blocking += 1
        elif finding.severity == "high" and active.block_on_high:
            blocking += 1
        elif finding.severity == "medium" and active.block_on_medium:
            blocking += 1
    if blocking:
        return CIStatusDecision(
            state="failure",
            description=f"AI review found {blocking} blocking finding(s); see the review report comment.",
            ci_conclusion=normalized_ci,
            blocking_findings=blocking,
        )

    if result.status in ("FAILED", "PARTIAL") or result.partial:
        if active.block_on_partial:
            return CIStatusDecision(
                state="failure",
                description=f"AI review is incomplete ({result.status}); run is not a pass.",
                ci_conclusion=normalized_ci,
            )
        return CIStatusDecision(
            state="neutral",
            description=f"AI review completed with status {result.status}; no policy-blocking findings.",
            ci_conclusion=normalized_ci,
        )
    if result.status == "CANCELLED":
        return CIStatusDecision(
            state="failure" if active.block_on_partial else "neutral",
            description="AI review was cancelled before completion.",
            ci_conclusion=normalized_ci,
        )
    return CIStatusDecision(
        state="success",
        description=f"AI review passed: {len(active_findings)} non-blocking finding(s).",
        quality_gate_passed=True,
        ci_conclusion=normalized_ci,
    )


def publish_github_commit_status(
    *,
    api_url: str,
    token: str,
    repo_ref: str,
    sha: str,
    decision: CIStatusDecision,
    target_url: str = "",
    allowed_hosts: tuple[str, ...] = ("api.github.com", "github.com"),
    transport: httpx.BaseTransport | None = None,
    timeout_s: float = 20.0,
) -> dict[str, object]:
    """Post the AI review status to GitHub. Requires a short 40-char commit SHA."""
    if not token:
        raise ProviderAuthError("GitHub token is required to publish a commit status")
    parts = [p for p in repo_ref.strip("/").split("/") if p]
    if len(parts) != 2:
        raise ProviderError(f"invalid GitHub repo reference {repo_ref!r}; expected 'owner/repo'")
    if len(sha) != 40 or any(c not in "0123456789abcdefABCDEF" for c in sha):
        raise ProviderError("commit status requires a full 40-character hexadecimal SHA")
    base = validate_outbound_url(api_url.rstrip("/"), allowed_hosts).rstrip("/")
    payload: dict[str, object] = {
        "state": decision.state,
        "context": decision.context,
        "description": decision.description[:140],
    }
    if target_url:
        payload["target_url"] = target_url
    headers = {
        "Accept": "application/vnd.github+json",
        "Authorization": f"Bearer {token}",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "pr-sentinel/0.1.0",
    }
    url = f"{base}/repos/{parts[0]}/{parts[1]}/statuses/{sha}"
    try:
        with httpx.Client(timeout=timeout_s, transport=transport, follow_redirects=False) as client:
            resp = client.post(url, headers=headers, json=payload)
    except httpx.HTTPError as exc:
        raise ProviderError(f"GitHub commit status request failed: {exc}", retryable=True) from exc
    if resp.status_code in (401, 403):
        raise ProviderAuthError(f"GitHub status authorization error (HTTP {resp.status_code})")
    if resp.status_code == 429:
        raise ProviderRateLimitError("GitHub returned HTTP 429 rate limit")
    if resp.status_code >= 400:
        raise ProviderError(
            f"GitHub commit status error (HTTP {resp.status_code})", retryable=resp.status_code >= 500
        )
    parse_json_object(resp, "GitHub")
    return {"published": True, "context": decision.context, "state": decision.state}
