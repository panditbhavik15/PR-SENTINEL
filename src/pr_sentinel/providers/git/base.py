"""Git provider adapter contracts and shared metadata types."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal, Protocol

from pr_sentinel.core.models import ChangeRequest, NormalizedDiff, ReviewResult

AdapterStatus = Literal["IMPLEMENTED", "MOCK-TESTED", "LIVE-INTEGRATION-TESTED", "NOT IMPLEMENTED"]


@dataclass(frozen=True)
class ReviewTarget:
    repo_ref: str
    pr_number: int | None = None
    base_ref: str = "main"
    head_ref: str = "HEAD"
    local_path: Path | None = None
    patch_file: Path | None = None


@dataclass(frozen=True)
class ChangedFileEntry:
    file_path: str
    old_path: str | None = None
    change_type: str = "modified"
    lines_added: int = 0
    lines_deleted: int = 0
    patch: str | None = None
    truncated: bool = False


@dataclass(frozen=True)
class PublishResult:
    published: bool
    dry_run: bool
    provider: str
    comment_ids: list[str] = field(default_factory=list)
    summary_markdown: str = ""
    warnings: list[str] = field(default_factory=list)


class GitProviderAdapter(Protocol):
    name: str
    integration_status: AdapterStatus

    def fetch_change_metadata(self, target: ReviewTarget) -> ChangeRequest: ...
    def list_changed_files(self, target: ReviewTarget) -> list[ChangedFileEntry]: ...
    def fetch_diff(self, target: ReviewTarget) -> NormalizedDiff: ...
    def supports_clone_fallback(self) -> bool: ...
    def publish_review(
        self,
        target: ReviewTarget,
        result: ReviewResult,
        *,
        dry_run: bool = True,
    ) -> PublishResult: ...
