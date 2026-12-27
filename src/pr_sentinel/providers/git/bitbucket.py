"""Bitbucket Cloud adapter (handles strict 200-file / 8,000-line Cloud caps cleanly)."""

from __future__ import annotations

import hashlib
import hmac
from typing import Any

import httpx

from pr_sentinel.config import validate_outbound_url
from pr_sentinel.core.diff_normalizer import parse_unified_diff, sanitize_repo_path
from pr_sentinel.core.models import ChangeRequest, NormalizedDiff, RepositoryRef, ReviewResult
from pr_sentinel.errors import (
    ProviderAuthError,
    ProviderError,
    ProviderLimitError,
    ProviderRateLimitError,
)
from pr_sentinel.exporters.markdown import export_markdown
from pr_sentinel.providers.git.base import AdapterStatus, ChangedFileEntry, PublishResult, ReviewTarget

BITBUCKET_CLOUD_FILE_CAP = 200
BITBUCKET_CLOUD_LINE_CAP = 8_000


def verify_bitbucket_webhook_signature(body: bytes, signature_header: str, secret: str) -> bool:
    """Verify Bitbucket `X-Hub-Signature` using constant-time HMAC-SHA256."""
    if not secret or not signature_header or not signature_header.startswith("sha256="):
        return False
    expected = "sha256=" + hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature_header.strip())


def _split_repo(repo_ref: str) -> tuple[str, str]:
    parts = [p for p in repo_ref.strip("/").split("/") if p]
    if len(parts) != 2:
        raise ProviderError(f"invalid Bitbucket repo reference {repo_ref!r}; expected 'workspace/repo'")
    return parts[0], parts[1]


class BitbucketAdapter:
    """Thin typed httpx adapter for Bitbucket Cloud API 2.0 (mock-tested unless live creds supplied)."""

    name = "bitbucket"
    integration_status: AdapterStatus = "MOCK-TESTED"

    def __init__(
        self,
        *,
        api_url: str = "https://api.bitbucket.org/2.0",
        token: str = "",
        allowed_hosts: tuple[str, ...] = ("api.bitbucket.org", "bitbucket.org"),
        transport: httpx.BaseTransport | None = None,
        timeout_s: float = 30.0,
    ) -> None:
        self.api_url = validate_outbound_url(api_url.rstrip("/"), allowed_hosts)
        self._token = token
        self._transport = transport
        self._timeout_s = timeout_s

    def _headers(self) -> dict[str, str]:
        headers = {"User-Agent": "pr-sentinel/0.1.0"}
        if self._token:
            headers["Authorization"] = f"Bearer {self._token}"
        return headers

    def _check_response(self, resp: httpx.Response) -> None:
        if resp.status_code in (401, 403):
            raise ProviderAuthError(f"Bitbucket authorization error (HTTP {resp.status_code})")
        if resp.status_code == 429:
            raise ProviderRateLimitError("Bitbucket returned HTTP 429 rate limit")
        if resp.status_code >= 400:
            raise ProviderError(f"Bitbucket API error (HTTP {resp.status_code})", retryable=resp.status_code >= 500)

    def fetch_change_metadata(self, target: ReviewTarget) -> ChangeRequest:
        if target.pr_number is None:
            raise ProviderError("BitbucketAdapter requires pr_number")
        ws, repo = _split_repo(target.repo_ref)
        url = f"{self.api_url}/repositories/{ws}/{repo}/pullrequests/{target.pr_number}"
        with httpx.Client(timeout=self._timeout_s, transport=self._transport, follow_redirects=False) as client:
            resp = client.get(url, headers=self._headers())
        self._check_response(resp)
        doc: dict[str, Any] = resp.json()
        src = doc.get("source") or {}
        dst = doc.get("destination") or {}
        return ChangeRequest(
            provider="bitbucket",
            repo=RepositoryRef(provider="bitbucket", repo_id=f"{ws}/{repo}", display_name=f"{ws}/{repo}"),
            kind="pull_request",
            number=target.pr_number,
            title=str(doc.get("title", "")),
            description=str(doc.get("description") or ""),
            author=str((doc.get("author") or {}).get("display_name", "")),
            base_ref=str((dst.get("branch") or {}).get("name", target.base_ref)),
            head_ref=str((src.get("branch") or {}).get("name", target.head_ref)),
            base_sha=str((dst.get("commit") or {}).get("hash", "")),
            head_sha=str((src.get("commit") or {}).get("hash", "")),
            url=str(((doc.get("links") or {}).get("html") or {}).get("href", "")),
        )

    def list_changed_files(self, target: ReviewTarget) -> list[ChangedFileEntry]:
        if target.pr_number is None:
            raise ProviderError("BitbucketAdapter requires pr_number")
        ws, repo = _split_repo(target.repo_ref)
        url: str | None = f"{self.api_url}/repositories/{ws}/{repo}/pullrequests/{target.pr_number}/diffstat"
        entries: list[ChangedFileEntry] = []
        total_lines = 0
        with httpx.Client(timeout=self._timeout_s, transport=self._transport, follow_redirects=False) as client:
            while url:
                resp = client.get(url, headers=self._headers())
                self._check_response(resp)
                doc = resp.json()
                for item in doc.get("values", []):
                    new_obj = item.get("new") or {}
                    old_obj = item.get("old") or {}
                    new_path = sanitize_repo_path(str(new_obj.get("path", "")))
                    old_path = sanitize_repo_path(str(old_obj.get("path", "")))
                    added = int(item.get("lines_added", 0))
                    deleted = int(item.get("lines_removed", 0))
                    total_lines += added + deleted
                    entries.append(
                        ChangedFileEntry(
                            file_path=new_path or old_path,
                            old_path=old_path if old_path and old_path != new_path else None,
                            change_type=str(item.get("status", "modified")),
                            lines_added=added,
                            lines_deleted=deleted,
                        )
                    )
                if len(entries) >= BITBUCKET_CLOUD_FILE_CAP or total_lines >= BITBUCKET_CLOUD_LINE_CAP:
                    raise ProviderLimitError(
                        f"Bitbucket Cloud cap hit (files={len(entries)}/{BITBUCKET_CLOUD_FILE_CAP}, "
                        f"lines={total_lines}/{BITBUCKET_CLOUD_LINE_CAP}); use git clone fallback"
                    )
                url = doc.get("next")
        return entries

    def fetch_diff(self, target: ReviewTarget) -> NormalizedDiff:
        if target.pr_number is None:
            raise ProviderError("BitbucketAdapter requires pr_number")
        # Check diffstat limits upfront so truncated Cloud diffs never pass silently!
        self.list_changed_files(target)
        change = self.fetch_change_metadata(target)
        ws, repo = _split_repo(target.repo_ref)
        url = f"{self.api_url}/repositories/{ws}/{repo}/pullrequests/{target.pr_number}/diff"
        with httpx.Client(timeout=self._timeout_s, transport=self._transport, follow_redirects=False) as client:
            resp = client.get(url, headers=self._headers())
        self._check_response(resp)
        return parse_unified_diff(resp.text, change, ingestion_mode="api")

    def supports_clone_fallback(self) -> bool:
        return True

    def publish_review(
        self,
        target: ReviewTarget,
        result: ReviewResult,
        *,
        dry_run: bool = True,
    ) -> PublishResult:
        marker = f"pr-sentinel:run:{result.change.repo.repo_id}:pr-{target.pr_number}"
        body = export_markdown(result, idempotency_marker=marker)
        if dry_run:
            return PublishResult(published=False, dry_run=True, provider=self.name, summary_markdown=body)
        if target.pr_number is None:
            raise ProviderError("BitbucketAdapter publish_review requires pr_number")
        ws, repo = _split_repo(target.repo_ref)
        url = f"{self.api_url}/repositories/{ws}/{repo}/pullrequests/{target.pr_number}/comments"
        with httpx.Client(timeout=self._timeout_s, transport=self._transport, follow_redirects=False) as client:
            resp = client.post(url, headers=self._headers(), json={"content": {"raw": body}})
        self._check_response(resp)
        return PublishResult(
            published=True,
            dry_run=False,
            provider=self.name,
            comment_ids=[str(resp.json().get("id", ""))],
            summary_markdown=body,
        )
