"""Mandatory File-Status Ledger enforcing zero silent skips."""

from __future__ import annotations

from collections import Counter

from pr_sentinel.core.models import (
    CompletenessSummary,
    FileStatus,
    FileStatusEntry,
    ParseMode,
    ScannerStatus,
    utc_now_iso,
)


class FileStatusLedger:
    """Tracks exactly one explicit status per changed file in a review run."""

    def __init__(self, entries: list[FileStatusEntry] | None = None) -> None:
        self._entries: dict[str, FileStatusEntry] = {}
        for entry in entries or []:
            self._entries[entry.file_path] = entry

    def add(self, entry: FileStatusEntry) -> None:
        self._entries[entry.file_path] = entry

    def get(self, file_path: str) -> FileStatusEntry | None:
        return self._entries.get(file_path)

    def entries(self) -> list[FileStatusEntry]:
        return [self._entries[k] for k in sorted(self._entries)]

    def mark_reviewed(self, file_path: str, *, batch_id: str | None = None) -> None:
        entry = self._require(file_path)
        entry.status = FileStatus.REVIEWED
        entry.reason_code = None
        entry.reason_detail = None
        if batch_id and batch_id not in entry.batch_ids:
            entry.batch_ids.append(batch_id)
        entry.updated_at = utc_now_iso()

    def mark_excluded(self, file_path: str, reason_code: str, detail: str) -> None:
        entry = self._require(file_path)
        entry.status = FileStatus.EXCLUDED
        entry.reason_code = reason_code
        entry.reason_detail = detail
        entry.updated_at = utc_now_iso()

    def mark_failed(self, file_path: str, reason_code: str, detail: str, *, batch_id: str | None = None) -> None:
        entry = self._require(file_path)
        entry.status = FileStatus.FAILED
        entry.reason_code = reason_code
        entry.reason_detail = detail
        if batch_id and batch_id not in entry.batch_ids:
            entry.batch_ids.append(batch_id)
        entry.updated_at = utc_now_iso()

    def set_parse_mode(self, file_path: str, mode: ParseMode) -> None:
        entry = self._require(file_path)
        entry.parse_mode = mode
        entry.updated_at = utc_now_iso()

    def set_scanner_status(self, file_path: str, status: ScannerStatus) -> None:
        entry = self._require(file_path)
        entry.scanner_status = status
        entry.updated_at = utc_now_iso()

    def add_batch(self, file_path: str, batch_id: str) -> None:
        entry = self._require(file_path)
        if batch_id not in entry.batch_ids:
            entry.batch_ids.append(batch_id)
            entry.updated_at = utc_now_iso()

    def assert_invariant(self, expected_paths: set[str]) -> None:
        """Guarantee every changed file exists exactly once in the ledger."""
        actual_paths = set(self._entries)
        missing = sorted(expected_paths - actual_paths)
        extra = sorted(actual_paths - expected_paths)
        if missing or extra:
            raise AssertionError(
                f"File-Status Ledger invariant violated: missing={missing}, extra={extra}"
            )

    def summarize(self) -> CompletenessSummary:
        counts: Counter[FileStatus] = Counter()
        excluded_reasons: Counter[str] = Counter()
        failed_reasons: Counter[str] = Counter()
        reviewable = 0

        for entry in self._entries.values():
            counts[entry.status] += 1
            if entry.llm_eligible:
                reviewable += 1
            if entry.status == FileStatus.EXCLUDED:
                excluded_reasons[entry.reason_code or "unspecified"] += 1
            elif entry.status == FileStatus.FAILED:
                failed_reasons[entry.reason_code or "unspecified"] += 1

        total = len(self._entries)
        reviewed = counts[FileStatus.REVIEWED]
        excluded = counts[FileStatus.EXCLUDED]
        failed = counts[FileStatus.FAILED]
        pending = counts[FileStatus.PENDING]

        if total == 0:
            return CompletenessSummary(
                total_files=0,
                reviewed_files=0,
                excluded_files=0,
                failed_files=0,
                pending_files=0,
                reviewable_files=0,
                accounted_pct=100.0,
                processed_pct=100.0,
                reviewed_pct=100.0,
            )

        accounted_pct = round(((reviewed + excluded + failed + pending) / total) * 100.0, 2)
        processed_pct = round(((reviewed + excluded) / total) * 100.0, 2)
        reviewed_pct = round((reviewed / reviewable) * 100.0, 2) if reviewable > 0 else 100.0

        return CompletenessSummary(
            total_files=total,
            reviewed_files=reviewed,
            excluded_files=excluded,
            failed_files=failed,
            pending_files=pending,
            reviewable_files=reviewable,
            accounted_pct=accounted_pct,
            processed_pct=processed_pct,
            reviewed_pct=reviewed_pct,
            excluded_by_reason=dict(sorted(excluded_reasons.items())),
            failed_by_reason=dict(sorted(failed_reasons.items())),
        )

    def _require(self, file_path: str) -> FileStatusEntry:
        entry = self._entries.get(file_path)
        if entry is None:
            raise KeyError(f"file not registered in ledger: {file_path!r}")
        return entry
