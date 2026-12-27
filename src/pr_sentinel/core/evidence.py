"""Deterministic evidence & line-location validation (anti-hallucination gate)."""

from __future__ import annotations

import hashlib
import re

from pr_sentinel.core.models import (
    FileDiff,
    ProvenanceLabel,
    RejectedFinding,
    ReviewFinding,
    VerificationState,
)

_WS_RE = re.compile(r"\s+")


def _normalize(text: str) -> str:
    return _WS_RE.sub(" ", text).strip()


def _snippet_matches_text(snippet: str, haystack: str) -> bool:
    norm_snip = _normalize(snippet)
    if not norm_snip:
        return False
    norm_hay = _normalize(haystack)
    if norm_snip in norm_hay:
        return True
    # Check line-by-line normalized containment for multi-line snippets.
    snip_lines = [_normalize(ln) for ln in snippet.splitlines() if ln.strip()]
    if len(snip_lines) >= 2:
        matched = sum(1 for ln in snip_lines if ln in norm_hay)
        return matched >= max(1, int(len(snip_lines) * 0.7))
    return False


def _rejection_id(batch_id: str, finding_path: str, line: int | None, reason: str) -> str:
    raw = f"{batch_id}:{finding_path}:{line}:{reason}".encode()
    return "rej-" + hashlib.sha256(raw).hexdigest()[:12]


def validate_findings_evidence(
    findings: list[ReviewFinding],
    diffs_by_path: dict[str, FileDiff],
    *,
    batch_id_by_finding: dict[str, str] | None = None,
    include_context_lines: bool = True,
) -> tuple[list[ReviewFinding], list[RejectedFinding]]:
    """Verify file paths, line ranges, and supporting code snippets deterministically.

    Deterministic scanner findings (`CONFIRMED_SCANNER_FINDING`) are NEVER silently dropped
    by AI validation errors; if their line exceeds reconstructed diff text, they stay marked
    `SCANNER_VERIFIED` with exact tool provenance.
    """
    verified: list[ReviewFinding] = []
    rejected: list[RejectedFinding] = []
    batch_lookup = batch_id_by_finding or {}

    for finding in findings:
        bid = batch_lookup.get(finding.finding_id, "unknown")
        if finding.provenance == ProvenanceLabel.CONFIRMED_SCANNER_FINDING:
            # Always preserve scanner findings; tag scope if file is in diff.
            fdiff = diffs_by_path.get(finding.file_path)
            if fdiff is not None:
                changed = fdiff.changed_new_lines()
                if any(finding.line_start <= ln <= finding.line_end for ln in changed):
                    finding.scope = "changed_line"
                elif fdiff.visible_new_lines():
                    finding.scope = "context_line"
            finding.verification_state = VerificationState.SCANNER_VERIFIED
            verified.append(finding)
            continue

        fdiff = diffs_by_path.get(finding.file_path)
        if fdiff is None:
            rejected.append(
                RejectedFinding(
                    rejection_id=_rejection_id(bid, finding.file_path, finding.line_start, "missing_file"),
                    batch_id=bid,
                    raw_file_path=finding.file_path,
                    raw_line_start=finding.line_start,
                    raw_title=finding.title,
                    reason="missing_file",
                    detail=f"file {finding.file_path!r} is not part of this change set",
                )
            )
            continue

        changed_lines = fdiff.changed_new_lines()
        visible_lines = fdiff.visible_new_lines()
        full_lines = fdiff.full_content.splitlines() if fdiff.full_content is not None else None
        max_line = len(full_lines) if full_lines is not None else (max(visible_lines) if visible_lines else 0)

        if max_line > 0 and (finding.line_start > max_line or finding.line_end > max_line):
            rejected.append(
                RejectedFinding(
                    rejection_id=_rejection_id(bid, finding.file_path, finding.line_start, "line_out_of_bounds"),
                    batch_id=bid,
                    raw_file_path=finding.file_path,
                    raw_line_start=finding.line_start,
                    raw_title=finding.title,
                    reason="line_out_of_bounds",
                    detail=f"lines {finding.line_start}-{finding.line_end} exceed file max line {max_line}",
                )
            )
            continue

        # Construct allowed evidence window around cited range.
        window_text = ""
        if full_lines is not None:
            lo = max(0, finding.line_start - 4)
            hi = min(len(full_lines), finding.line_end + 4)
            window_text = "\n".join(full_lines[lo:hi])
        else:
            snippet_pool = [
                ln.content
                for h in fdiff.hunks
                for ln in h.lines
                if ln.new_line is not None and (finding.line_start - 4) <= ln.new_line <= (finding.line_end + 4)
            ]
            window_text = "\n".join(snippet_pool) or fdiff.to_patch_text()

        if not _snippet_matches_text(finding.evidence_snippet, window_text):
            rejected.append(
                RejectedFinding(
                    rejection_id=_rejection_id(bid, finding.file_path, finding.line_start, "snippet_mismatch"),
                    batch_id=bid,
                    raw_file_path=finding.file_path,
                    raw_line_start=finding.line_start,
                    raw_title=finding.title,
                    reason="snippet_mismatch",
                    detail="evidence_snippet did not match actual code near cited line range",
                )
            )
            continue

        # Determine changed_line vs context_line vs cross_file scope.
        if finding.category == "cross_file" or finding.related_locations:
            finding.scope = "cross_file"
        elif any(finding.line_start <= ln <= finding.line_end for ln in changed_lines):
            finding.scope = "changed_line"
        else:
            finding.scope = "context_line"
            if not include_context_lines:
                rejected.append(
                    RejectedFinding(
                        rejection_id=_rejection_id(bid, finding.file_path, finding.line_start, "suppressed_path"),
                        batch_id=bid,
                        raw_file_path=finding.file_path,
                        raw_line_start=finding.line_start,
                        raw_title=finding.title,
                        reason="suppressed_path",
                        detail="finding outside changed lines suppressed by include_context_lines=false",
                    )
                )
                continue

        finding.verification_state = (
            VerificationState.MANUAL_CHECK_NEEDED
            if finding.provenance == ProvenanceLabel.REQUIRES_MANUAL_VERIFICATION
            else VerificationState.VERIFIED
        )
        verified.append(finding)

    return verified, rejected
