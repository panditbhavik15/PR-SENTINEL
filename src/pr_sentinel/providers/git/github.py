"""GitHub REST adapter (pagination, 406 clone fallback signaling, HMAC verify, dry-run publish)."""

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

GITHUB_FILES_CEILING = 3_000


def verify_github_webhook_signature(body: bytes, signature_header: str, secret: str) -> bool:
    """Verify `X-Hub-Signature-256` using constant-time HMAC-SHA256 comparison."""
    if not secret or not signature_header or not signature_header.startswith("sha256="):
        return False
    expected = "sha256=" + hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature_header.strip())


def _split_repo(repo_ref: str) -> tuple[str, str]:
    parts = [p for p in repo_ref.strip("/").split("/") if p]
    if len(parts) != 2:
        raise ProviderError(f"invalid GitHub repo reference {repo_ref!r}; expected 'owner/repo'")
    return parts[0], parts[1]


class GitHubAdapter:
    """Thin typed httpx adapter for GitHub Cloud and GHES (mock-tested unless live creds supplied)."""

    name = "github"
    integration_status: AdapterStatus = "MOCK-TESTED"

    def __init__(
        self,
        *,
        api_url: str = "https://api.github.com",
        token: str = "",
        allowed_hosts: tuple[str, ...] = ("api.github.com", "github.com"),
        transport: httpx.BaseTransport | None = None,
        timeout_s: float = 30.0,
    ) -> None:
        self.api_url = validate_outbound_url(api_url.rstrip("/"), allowed_hosts)
        self._token = token
        self._transport = transport
        self._timeout_s = timeout_s

    def _headers(self, accept: str = "application/vnd.github+json") -> dict[str, str]:
        headers = {
            "Accept": accept,
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "pr-sentinel/0.1.0",
        }
        if self._token:
            headers["Authorization"] = f"Bearer {self._token}"
        return headers

    def _check_response(self, resp: httpx.Response) -> None:
        if resp.status_code in (401, 403):
            if resp.headers.get("x-ratelimit-remaining") == "0":
                raise ProviderRateLimitError("GitHub rate limit exhausted")
            raise ProviderAuthError(f"GitHub authorization error (HTTP {resp.status_code})")
        if resp.status_code == 429:
            raise ProviderRateLimitError("GitHub returned HTTP 429 rate limit")
        if resp.status_code == 406:
            raise ProviderLimitError(
                "GitHub unified diff exceeded size/file limit (HTTP 406); use git clone fallback"
            )
        if resp.status_code >= 400:
            raise ProviderError(f"GitHub API error (HTTP {resp.status_code})", retryable=resp.status_code >= 500)

    def fetch_change_metadata(self, target: ReviewTarget) -> ChangeRequest:
        if target.pr_number is None:
            raise ProviderError("GitHubAdapter requires pr_number")
        owner, repo = _split_repo(target.repo_ref)
        url = f"{self.api_url}/repos/{owner}/{repo}/pulls/{target.pr_number}"
        with httpx.Client(timeout=self._timeout_s, transport=self._transport, follow_redirects=False) as client:
            resp = client.get(url, headers=self._headers())
        self._check_response(resp)
        doc: dict[str, Any] = resp.json()
        return ChangeRequest(
            provider="github",
            repo=RepositoryRef(provider="github", repo_id=f"{owner}/{repo}", display_name=f"{owner}/{repo}"),
            kind="pull_request",
            number=target.pr_number,
            title=str(doc.get("title", "")),
            description=str(doc.get("body") or ""),
            author=str((doc.get("user") or {}).get("login", "")),
            base_ref=str((doc.get("base") or {}).get("ref", target.base_ref)),
            head_ref=str((doc.get("head") or {}).get("ref", target.head_ref)),
            base_sha=str((doc.get("base") or {}).get("sha", "")),
            head_sha=str((doc.get("head") or {}).get("sha", "")),
            url=str(doc.get("html_url") or ""),
        )

    def list_changed_files(self, target: ReviewTarget) -> list[ChangedFileEntry]:
        if target.pr_number is None:
            raise ProviderError("GitHubAdapter requires pr_number")
        owner, repo = _split_repo(target.repo_ref)
        entries: list[ChangedFileEntry] = []
        page = 1
        with httpx.Client(timeout=self._timeout_s, transport=self._transport, follow_redirects=False) as client:
            while True:
                url = f"{self.api_url}/repos/{owner}/{repo}/pulls/{target.pr_number}/files"
                resp = client.get(url, headers=self._headers(), params={"per_page": 100, "page": page})
                self._check_response(resp)
                batch = resp.json()
                if not isinstance(batch, list) or not batch:
                    break
                for item in batch:
                    raw_path = str(item.get("filename", ""))
                    safe_path = sanitize_repo_path(raw_path)
                    old_raw = item.get("previous_filename")
                    entries.append(
                        ChangedFileEntry(
                            file_path=safe_path,
                            old_path=sanitize_repo_path(str(old_raw)) if old_raw else None,
                            change_type=str(item.get("status", "modified")),
                            lines_added=int(item.get("additions", 0)),
                            lines_deleted=int(item.get("deletions", 0)),
                            patch=item.get("patch"),
                            truncated="patch" not in item,
                        )
                    )
                if len(entries) >= GITHUB_FILES_CEILING:
                    raise ProviderLimitError(
                        f"GitHub /files reached {GITHUB_FILES_CEILING}-file API ceiling; use git clone fallback"
                    )
                if len(batch) < 100:
                    break
                page += 1
        return entries

    def fetch_diff(self, target: ReviewTarget) -> NormalizedDiff:
        if target.pr_number is None:
            raise ProviderError("GitHubAdapter requires pr_number")
        change = self.fetch_change_metadata(target)
        owner, repo = _split_repo(target.repo_ref)
        url = f"{self.api_url}/repos/{owner}/{repo}/pulls/{target.pr_number}"
        with httpx.Client(timeout=self._timeout_s, transport=self._transport, follow_redirects=False) as client:
            resp = client.get(url, headers=self._headers(accept="application/vnd.github.v3.diff"))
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
            raise ProviderError("GitHubAdapter publish_review requires pr_number")
        owner, repo = _split_repo(target.repo_ref)
        base_comments = f"{self.api_url}/repos/{owner}/{repo}/issues/{target.pr_number}/comments"
        with httpx.Client(timeout=self._timeout_s, transport=self._transport, follow_redirects=False) as client:
            existing = client.get(base_comments, headers=self._headers(), params={"per_page": 100})
            self._check_response(existing)
            match_id: int | None = None
            for comment in existing.json() if isinstance(existing.json(), list) else []:
                if marker in str(comment.get("body", "")):
                    match_id = int(comment["id"])
                    break
            if match_id is not None:
                upd = client.patch(
                    f"{self.api_url}/repos/{owner}/{repo}/issues/comments/{match_id}",
                    headers=self._headers(),
                    json={"body": body},
                )
                self._check_response(upd)
                cid = str(match_id)
            else:
                crt = client.post(base_comments, headers=self._headers(), json={"body": body})
                self._check_response(crt)
                cid = str(crt.json().get("id", ""))
        return PublishResult(published=True, dry_run=False, provider=self.name, comment_ids=[cid], summary_markdown=body)
