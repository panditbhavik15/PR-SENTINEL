"""Severity ranking, threshold filtering, and suppression rules."""

from __future__ import annotations

import fnmatch

from pr_sentinel.core.models import ProvenanceLabel, RejectedFinding, ReviewFinding

_SEVERITY_WEIGHT = {"critical": 50, "high": 40, "medium": 30, "low": 20, "info": 10}
_PROVENANCE_WEIGHT = {
    ProvenanceLabel.CONFIRMED_SCANNER_FINDING: 15,
    ProvenanceLabel.REQUIRES_MANUAL_VERIFICATION: 8,
    ProvenanceLabel.AI_SUGGESTED_FINDING: 5,
}
_SCOPE_WEIGHT = {"changed_line": 6, "cross_file": 5, "context_line": 1}
_CATEGORY_WEIGHT = {
    "secret": 6,
    "security": 6,
    "dependency": 5,
    "runtime_bug": 5,
    "logic_error": 5,
    "race_condition": 5,
    "type_null": 4,
    "resource_memory": 4,
    "error_handling": 4,
    "api_misuse": 4,
    "cross_file": 4,
    "regression": 4,
    "performance": 2,
    "maintainability": 1,
}


def finding_score(finding: ReviewFinding) -> int:
    return (
        _SEVERITY_WEIGHT[finding.severity]
        + _PROVENANCE_WEIGHT[finding.provenance]
        + _SCOPE_WEIGHT[finding.scope]
        + _CATEGORY_WEIGHT.get(finding.category, 1)
    )


def rank_and_filter_findings(
    findings: list[ReviewFinding],
    *,
    min_severity: str = "info",
    suppressed_rules: list[str] | None = None,
    suppressed_paths: list[str] | None = None,
    max_findings: int = 200,
) -> tuple[list[ReviewFinding], list[RejectedFinding]]:
    """Apply configurable thresholds and suppression rules, then rank findings."""
    threshold = _SEVERITY_WEIGHT.get(min_severity, 10)
    sup_rules = set(suppressed_rules or [])
    sup_paths = list(suppressed_paths or [])

    kept: list[ReviewFinding] = []
    suppressed: list[RejectedFinding] = []

    for finding in findings:
        if finding.rule_id and finding.rule_id in sup_rules:
            suppressed.append(
                RejectedFinding(
                    rejection_id=f"sup-{finding.finding_id[:10]}",
                    batch_id="policy",
                    raw_file_path=finding.file_path,
                    raw_line_start=finding.line_start,
                    raw_title=finding.title,
                    reason="suppressed_rule",
                    detail=f"rule_id {finding.rule_id!r} suppressed by review policy",
                )
            )
            continue
        if any(fnmatch.fnmatch(finding.file_path, pat) for pat in sup_paths):
            suppressed.append(
                RejectedFinding(
                    rejection_id=f"sup-{finding.finding_id[:10]}",
                    batch_id="policy",
                    raw_file_path=finding.file_path,
                    raw_line_start=finding.line_start,
                    raw_title=finding.title,
                    reason="suppressed_path",
                    detail=f"path {finding.file_path!r} matched suppression policy",
                )
            )
            continue
        if _SEVERITY_WEIGHT[finding.severity] < threshold:
            continue
        kept.append(finding)

    kept.sort(key=lambda f: (-finding_score(f), f.file_path, f.line_start, f.finding_id))
    return kept[:max_findings], suppressed
