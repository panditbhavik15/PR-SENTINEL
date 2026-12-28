"""GitLab Cloud & Self-Managed MR adapter (mock-tested; live tests require credentials)."""

from __future__ import annotations

import hmac
from urllib.parse import quote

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
from pr_sentinel.providers.git.base import (
    AdapterStatus,
    ChangedFileEntry,
    PublishResult,
    ReviewTarget,
    as_dict,
    parse_json_list,
    parse_json_object,
)


def verify_gitlab_webhook_token(header_token: str, expected_token: str) -> bool:
    """Verify `X-Gitlab-Token` in constant time."""
    if not expected_token or not header_token:
        return False
    return hmac.compare_digest(expected_token, header_token.strip())


class GitLabAdapter:
    """Thin typed httpx adapter for GitLab.com and Self-Managed GitLab REST v4 API."""

    name = "gitlab"
    integration_status: AdapterStatus = "MOCK-TESTED"

    def __init__(
        self,
        *,
        api_url: str = "https://gitlab.com/api/v4",
        token: str = "",
        allowed_hosts: tuple[str, ...] = ("gitlab.com",),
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
            headers["PRIVATE-TOKEN"] = self._token
        return headers

    def _check_response(self, resp: httpx.Response) -> None:
        if resp.status_code in (401, 403):
            raise ProviderAuthError(f"GitLab authorization error (HTTP {resp.status_code})")
        if resp.status_code == 429:
            raise ProviderRateLimitError("GitLab returned HTTP 429 rate limit")
        if resp.status_code >= 400:
            raise ProviderError(f"GitLab API error (HTTP {resp.status_code})", retryable=resp.status_code >= 500)

    def fetch_change_metadata(self, target: ReviewTarget) -> ChangeRequest:
        if target.pr_number is None:
            raise ProviderError("GitLabAdapter requires pr_number (merge request iid)")
        proj = quote(target.repo_ref, safe="")
        url = f"{self.api_url}/projects/{proj}/merge_requests/{target.pr_number}"
        with httpx.Client(timeout=self._timeout_s, transport=self._transport, follow_redirects=False) as client:
            resp = client.get(url, headers=self._headers())
        self._check_response(resp)
        doc = parse_json_object(resp, "GitLab")
        diff_refs = as_dict(doc.get("diff_refs"))
        author = as_dict(doc.get("author"))
        return ChangeRequest(
            provider="gitlab",
            repo=RepositoryRef(provider="gitlab", repo_id=target.repo_ref, display_name=target.repo_ref),
            kind="merge_request",
            number=target.pr_number,
            title=str(doc.get("title", "")),
            description=str(doc.get("description") or ""),
            author=str(author.get("username", "")),
            base_ref=str(doc.get("target_branch", target.base_ref)),
            head_ref=str(doc.get("source_branch", target.head_ref)),
            base_sha=str(diff_refs.get("base_sha", "")),
            head_sha=str(diff_refs.get("head_sha", "")),
            url=str(doc.get("web_url") or ""),
        )

    def list_changed_files(self, target: ReviewTarget) -> list[ChangedFileEntry]:
        if target.pr_number is None:
            raise ProviderError("GitLabAdapter requires pr_number (MR iid)")
        proj = quote(target.repo_ref, safe="")
        entries: list[ChangedFileEntry] = []
        page = 1
        with httpx.Client(timeout=self._timeout_s, transport=self._transport, follow_redirects=False) as client:
            while True:
                url = f"{self.api_url}/projects/{proj}/merge_requests/{target.pr_number}/diffs"
                resp = client.get(url, headers=self._headers(), params={"per_page": 100, "page": page})
                self._check_response(resp)
                batch = parse_json_list(resp, "GitLab")
                if not batch:
                    break
                for item in batch:
                    if not isinstance(item, dict):
                        raise ProviderError("GitLab /diffs returned a non-object entry")
                    raw_new = item.get("new_path")
                    raw_old = item.get("old_path")
                    raw_diff = item.get("diff")
                    if not isinstance(raw_new, str) or not isinstance(raw_old, str):
                        raise ProviderError("GitLab /diffs entry has invalid path fields")
                    if raw_diff is not None and not isinstance(raw_diff, str):
                        raise ProviderError("GitLab /diffs entry has an invalid diff field")
                    new_path = sanitize_repo_path(raw_new)
                    old_path = sanitize_repo_path(raw_old)
                    truncated = bool(item.get("too_large") or item.get("collapsed"))
                    if truncated:
                        raise ProviderLimitError(
                            f"GitLab MR diff entry {new_path!r} truncated/too_large; use git clone fallback"
                        )
                    ct = "added" if item.get("new_file") else "deleted" if item.get("deleted_file") else "renamed" if item.get("renamed_file") else "modified"
                    entries.append(
                        ChangedFileEntry(
                            file_path=new_path or old_path,
                            old_path=old_path if old_path and old_path != new_path else None,
                            change_type=ct,
                            patch=raw_diff or "",
                            truncated=truncated,
                        )
                    )
                if len(batch) < 100:
                    break
                page += 1
                if page > 100:
                    raise ProviderLimitError("GitLab /diffs pagination exceeded 100 pages; use git clone fallback")
        return entries

    def fetch_diff(self, target: ReviewTarget) -> NormalizedDiff:
        change = self.fetch_change_metadata(target)
        files = self.list_changed_files(target)
        raw_parts: list[str] = []
        for f in files:
            old_p = f.old_path or f.file_path
            raw_parts.append(f"diff --git a/{old_p} b/{f.file_path}")
            if f.change_type == "renamed" and f.old_path:
                raw_parts.append(f"rename from {f.old_path}")
                raw_parts.append(f"rename to {f.file_path}")
            raw_parts.append(f"--- a/{old_p}" if f.change_type != "added" else "--- /dev/null")
            raw_parts.append(f"+++ b/{f.file_path}" if f.change_type != "deleted" else "+++ /dev/null")
            if f.patch:
                raw_parts.append(f.patch)
        return parse_unified_diff("\n".join(raw_parts), change, ingestion_mode="api")

    def supports_clone_fallback(self) -> bool:
        return True

    def publish_review(
        self,
        target: ReviewTarget,
        result: ReviewResult,
        *,
        dry_run: bool = True,
    ) -> PublishResult:
        marker = f"pr-sentinel:run:{result.change.repo.repo_id}:mr-{target.pr_number}"
        body = export_markdown(result, idempotency_marker=marker)
        if dry_run:
            return PublishResult(published=False, dry_run=True, provider=self.name, summary_markdown=body)
        if target.pr_number is None:
            raise ProviderError("GitLabAdapter publish_review requires pr_number")
        proj = quote(target.repo_ref, safe="")
        notes_url = f"{self.api_url}/projects/{proj}/merge_requests/{target.pr_number}/notes"
        with httpx.Client(timeout=self._timeout_s, transport=self._transport, follow_redirects=False) as client:
            match_id: int | None = None
            for page in range(1, 21):
                existing = client.get(
                    notes_url, headers=self._headers(), params={"per_page": 100, "page": page}
                )
                self._check_response(existing)
                notes = parse_json_list(existing, "GitLab")
                for note in notes:
                    if not isinstance(note, dict):
                        raise ProviderError("GitLab notes response contained a non-object entry")
                    if marker in str(note.get("body", "")):
                        note_id = note.get("id")
                        if isinstance(note_id, bool) or not isinstance(note_id, (int, str)):
                            raise ProviderError("GitLab note entry is missing a valid id")
                        match_id = int(note_id)
                        break
                if match_id is not None or len(notes) < 100:
                    break
            if match_id is not None:
                resp = client.put(
                    f"{notes_url}/{match_id}", headers=self._headers(), json={"body": body}
                )
            else:
                resp = client.post(notes_url, headers=self._headers(), json={"body": body})
            self._check_response(resp)
            created = parse_json_object(resp, "GitLab")
            if "id" not in created:
                raise ProviderError("GitLab note response is missing an id")
        return PublishResult(
            published=True,
            dry_run=False,
            provider=self.name,
            comment_ids=[str(created["id"])],
            summary_markdown=body,
        )
