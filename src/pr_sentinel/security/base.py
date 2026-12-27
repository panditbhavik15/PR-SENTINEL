"""SecurityScannerAdapter protocol and normalized scanner result types."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol

from pr_sentinel.core.models import ReviewFinding, ScannerStatus


@dataclass(frozen=True)
class ScannerInfo:
    tool_name: str
    installed: bool
    version: str = "unknown"
    path: str | None = None
    license_note: str = ""


@dataclass
class ScannerRunResult:
    tool_name: str
    tool_version: str
    status: ScannerStatus
    duration_ms: int = 0
    ruleset_ref: str = ""
    findings: list[ReviewFinding] = field(default_factory=list)
    error_summary: str = ""


class SecurityScannerAdapter(Protocol):
    tool_name: str

    def detect(self) -> ScannerInfo: ...
    def scan(
        self,
        workspace: Path | None,
        target_files: list[str],
        *,
        timeout_s: float,
    ) -> ScannerRunResult: ...
