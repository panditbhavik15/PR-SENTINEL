"""Cross-batch deduplication and scanner-AI finding fusion."""

from __future__ import annotations

import re

from pr_sentinel.core.models import ProvenanceLabel, ReviewFinding

_TOKEN_RE = re.compile(r"[a-z0-9_]+")
_PROVENANCE_RANK = {
    ProvenanceLabel.CONFIRMED_SCANNER_FINDING: 3,
    ProvenanceLabel.REQUIRES_MANUAL_VERIFICATION: 2,
    ProvenanceLabel.AI_SUGGESTED_FINDING: 1,
}
_SEVERITY_RANK = {"critical": 5, "high": 4, "medium": 3, "low": 2, "info": 1}


def _title_tokens(text: str) -> set[str]:
    return {tok for tok in _TOKEN_RE.findall(text.lower()) if len(tok) >= 3}


def _jaccard(a: set[str], b: set[str]) -> float:
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def _is_duplicate(a: ReviewFinding, b: ReviewFinding) -> bool:
    if a.file_path != b.file_path:
        return False
    # Overlapping or within ±3 lines.
    if abs(a.line_start - b.line_start) > 3 and (a.line_end < b.line_start - 3 or b.line_end < a.line_start - 3):
        return False
    if a.rule_id and b.rule_id and a.rule_id == b.rule_id:
        return True
    if a.cwe_id and b.cwe_id and a.cwe_id == b.cwe_id:
        return True
    same_cat = a.category == b.category
    sim = _jaccard(_title_tokens(a.title + " " + a.description[:80]), _title_tokens(b.title + " " + b.description[:80]))
    if same_cat and sim >= 0.45:
        return True
    return sim >= 0.68


def deduplicate_findings(findings: list[ReviewFinding]) -> tuple[list[ReviewFinding], int]:
    """Merge duplicate findings while preserving strongest provenance (scanner > manual > AI)."""
    merged: list[ReviewFinding] = []
    merged_count = 0

    # Process strongest provenance first so deterministic scanner entries become cluster anchors.
    ordered = sorted(
        findings,
        key=lambda f: (
            -_PROVENANCE_RANK[f.provenance],
            -_SEVERITY_RANK[f.severity],
            f.file_path,
            f.line_start,
        ),
    )

    for candidate in ordered:
        matched_anchor: ReviewFinding | None = None
        for existing in merged:
            if _is_duplicate(existing, candidate):
                matched_anchor = existing
                break
        if matched_anchor is None:
            merged.append(candidate.model_copy(deep=True))
            continue

        merged_count += 1
        matched_anchor.merged_count += candidate.merged_count
        for tool in candidate.source_tools:
            if tool not in matched_anchor.source_tools:
                matched_anchor.source_tools.append(tool)
        if _SEVERITY_RANK[candidate.severity] > _SEVERITY_RANK[matched_anchor.severity]:
            matched_anchor.severity = candidate.severity
        # Attach AI contextual enrichment onto deterministic scanner findings without overwriting provenance!
        if (
            matched_anchor.provenance == ProvenanceLabel.CONFIRMED_SCANNER_FINDING
            and candidate.provenance != ProvenanceLabel.CONFIRMED_SCANNER_FINDING
            and not matched_anchor.ai_enrichment
        ):
            matched_anchor.ai_enrichment = candidate.description
            matched_anchor.confidence_basis = "hybrid_corroborated"
        if not matched_anchor.suggested_remediation and candidate.suggested_remediation:
            matched_anchor.suggested_remediation = candidate.suggested_remediation
        if not matched_anchor.cwe_id and candidate.cwe_id:
            matched_anchor.cwe_id = candidate.cwe_id
        for agent_name in [candidate.agent, *candidate.agents]:
            if agent_name and agent_name not in matched_anchor.agents:
                matched_anchor.agents.append(agent_name)
        for opinion in candidate.agent_opinions:
            if not any(existing.agent == opinion.agent for existing in matched_anchor.agent_opinions):
                matched_anchor.agent_opinions.append(opinion)
        for test_path in candidate.related_tests:
            if test_path not in matched_anchor.related_tests:
                matched_anchor.related_tests.append(test_path)
        for field_name in ("root_cause", "impact", "validation_method", "consensus_note"):
            if not getattr(matched_anchor, field_name) and getattr(candidate, field_name):
                setattr(matched_anchor, field_name, getattr(candidate, field_name))
        if matched_anchor.agent == "core" and candidate.agent != "core":
            matched_anchor.agent = candidate.agent

    return merged, merged_count
