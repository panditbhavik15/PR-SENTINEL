"""Git provider adapter contracts and shared metadata types."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal, Protocol, TypeVar

from pr_sentinel.core.models import ChangeRequest, NormalizedDiff, ReviewResult
from pr_sentinel.errors import ProviderError

AdapterStatus = Literal["IMPLEMENTED", "MOCK-TESTED", "LIVE-INTEGRATION-TESTED", "NOT IMPLEMENTED"]

_T = TypeVar("_T")


def parse_json_response(response: Any, provider: str, expected: type[_T]) -> _T:
    """Parse and type-check an external API JSON response; never trust its shape."""
    try:
        data = response.json()
    except (TypeError, ValueError) as exc:
        raise ProviderError(f"{provider} returned malformed JSON") from exc
    if not isinstance(data, expected):
        expected_name = "object" if expected is dict else "array"
        raise ProviderError(f"{provider} returned unexpected JSON structure (expected {expected_name})")
    return data


def parse_json_object(response: Any, provider: str) -> dict[str, Any]:
    return parse_json_response(response, provider, dict)


def parse_json_list(response: Any, provider: str) -> list[Any]:
    return parse_json_response(response, provider, list)


def as_dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def as_int(value: Any, default: int = 0) -> int:
    if isinstance(value, bool):
        return default
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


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
