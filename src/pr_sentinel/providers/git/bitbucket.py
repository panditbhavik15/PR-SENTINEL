"""Bitbucket Cloud adapter (handles strict 200-file / 8,000-line Cloud caps cleanly)."""

from __future__ import annotations

import hashlib
import hmac
from typing import Any
from urllib.parse import urlparse

import httpx

from pr_sentinel.config import validate_outbound_url
from pr_sentinel.core.diff_normalizer import parse_unified_diff, sanitize_repo_path
from pr_sentinel.core.models import ChangeRequest, NormalizedDiff, RepositoryRef, ReviewResult
from pr_sentinel.errors import (
    ProviderAuthError,
    ProviderError,
    ProviderLimitError,
    ProviderRateLimitError,
    SecurityPolicyError,
)
from pr_sentinel.exporters.markdown import export_markdown
from pr_sentinel.providers.git.base import (
    AdapterStatus,
    ChangedFileEntry,
    PublishResult,
    ReviewTarget,
    as_dict,
    as_int,
    parse_json_object,
)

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
        self._allowed_hosts = allowed_hosts
        self._token = token
        self._transport = transport
        self._timeout_s = timeout_s

    def _validated_next_url(self, next_url: Any, provider: str = "Bitbucket") -> str | None:
        """Only follow pagination URLs on the same API origin and allowed hosts."""
        if next_url is None:
            return None
        if not isinstance(next_url, str) or not next_url.strip():
            raise ProviderError(f"{provider} returned an invalid pagination URL")
        try:
            validated = validate_outbound_url(next_url, self._allowed_hosts)
        except SecurityPolicyError as exc:
            raise ProviderError(f"{provider} pagination URL rejected: {exc}") from exc
        base = urlparse(self.api_url)
        nxt = urlparse(validated)
        if (nxt.scheme, nxt.netloc) != (base.scheme, base.netloc):
            raise ProviderError(f"{provider} pagination URL changed origin; refusing to send credentials")
        return validated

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
        doc = parse_json_object(resp, "Bitbucket")
        src = as_dict(doc.get("source"))
        dst = as_dict(doc.get("destination"))
        author = as_dict(doc.get("author"))
        links = as_dict(doc.get("links"))
        return ChangeRequest(
            provider="bitbucket",
            repo=RepositoryRef(provider="bitbucket", repo_id=f"{ws}/{repo}", display_name=f"{ws}/{repo}"),
            kind="pull_request",
            number=target.pr_number,
            title=str(doc.get("title", "")),
            description=str(doc.get("description") or ""),
            author=str(author.get("display_name", "")),
            base_ref=str(as_dict(dst.get("branch")).get("name", target.base_ref)),
            head_ref=str(as_dict(src.get("branch")).get("name", target.head_ref)),
            base_sha=str(as_dict(dst.get("commit")).get("hash", "")),
            head_sha=str(as_dict(src.get("commit")).get("hash", "")),
            url=str(as_dict(links.get("html")).get("href", "")),
        )

    def list_changed_files(self, target: ReviewTarget) -> list[ChangedFileEntry]:
        if target.pr_number is None:
            raise ProviderError("BitbucketAdapter requires pr_number")
        ws, repo = _split_repo(target.repo_ref)
        url: str | None = f"{self.api_url}/repositories/{ws}/{repo}/pullrequests/{target.pr_number}/diffstat"
        entries: list[ChangedFileEntry] = []
        total_lines = 0
        pages = 0
        with httpx.Client(timeout=self._timeout_s, transport=self._transport, follow_redirects=False) as client:
            while url:
                pages += 1
                if pages > 100:
                    raise ProviderLimitError("Bitbucket diffstat pagination exceeded 100 pages; use git clone fallback")
                resp = client.get(url, headers=self._headers())
                self._check_response(resp)
                doc = parse_json_object(resp, "Bitbucket")
                values = doc.get("values", [])
                if not isinstance(values, list):
                    raise ProviderError("Bitbucket diffstat response has invalid values")
                for item in values:
                    if not isinstance(item, dict):
                        raise ProviderError("Bitbucket diffstat returned a non-object entry")
                    new_obj = as_dict(item.get("new"))
                    old_obj = as_dict(item.get("old"))
                    raw_new = new_obj.get("path", "")
                    raw_old = old_obj.get("path", "")
                    if not isinstance(raw_new, str) or not isinstance(raw_old, str):
                        raise ProviderError("Bitbucket diffstat entry has invalid path fields")
                    new_path = sanitize_repo_path(raw_new)
                    old_path = sanitize_repo_path(raw_old)
                    added = as_int(item.get("lines_added", 0))
                    deleted = as_int(item.get("lines_removed", 0))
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
                next_url = self._validated_next_url(doc.get("next"))
                if (
                    len(entries) > BITBUCKET_CLOUD_FILE_CAP
                    or (next_url is not None and len(entries) >= BITBUCKET_CLOUD_FILE_CAP)
                    or total_lines >= BITBUCKET_CLOUD_LINE_CAP
                ):
                    raise ProviderLimitError(
                        f"Bitbucket Cloud cap hit (files={len(entries)}/{BITBUCKET_CLOUD_FILE_CAP}, "
                        f"lines={total_lines}/{BITBUCKET_CLOUD_LINE_CAP}); use git clone fallback"
                    )
                url = next_url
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
        url: str | None = f"{self.api_url}/repositories/{ws}/{repo}/pullrequests/{target.pr_number}/comments"
        with httpx.Client(timeout=self._timeout_s, transport=self._transport, follow_redirects=False) as client:
            match_id: int | None = None
            pages = 0
            while url and match_id is None:
                pages += 1
                if pages > 20:
                    break
                existing = client.get(url, headers=self._headers())
                self._check_response(existing)
                doc = parse_json_object(existing, "Bitbucket")
                values = doc.get("values", [])
                if not isinstance(values, list):
                    raise ProviderError("Bitbucket comments response has invalid values")
                for comment in values:
                    if not isinstance(comment, dict):
                        raise ProviderError("Bitbucket comments response contained a non-object entry")
                    raw_body = as_dict(comment.get("content")).get("raw", "")
                    if marker in str(raw_body):
                        cid_val = comment.get("id")
                        if isinstance(cid_val, bool) or not isinstance(cid_val, (int, str)):
                            raise ProviderError("Bitbucket comment entry is missing a valid id")
                        match_id = int(cid_val)
                        break
                url = self._validated_next_url(doc.get("next"))
            if match_id is not None:
                resp = client.put(
                    f"{self.api_url}/repositories/{ws}/{repo}/pullrequests/{target.pr_number}/comments/{match_id}",
                    headers=self._headers(),
                    json={"content": {"raw": body}},
                )
            else:
                resp = client.post(
                    f"{self.api_url}/repositories/{ws}/{repo}/pullrequests/{target.pr_number}/comments",
                    headers=self._headers(),
                    json={"content": {"raw": body}},
                )
            self._check_response(resp)
            created = parse_json_object(resp, "Bitbucket")
            if "id" not in created:
                raise ProviderError("Bitbucket comment response is missing an id")
        return PublishResult(
            published=True,
            dry_run=False,
            provider=self.name,
            comment_ids=[str(created["id"])],
            summary_markdown=body,
        )
