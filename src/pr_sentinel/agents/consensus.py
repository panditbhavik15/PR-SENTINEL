"""Review consensus: merge agent opinions, resolve conflicts, and score evidence."""

from __future__ import annotations

import hashlib
import re
from typing import Any, Literal

from pr_sentinel.core.models import (
    AgentOpinion,
    FindingStatus,
    ProvenanceLabel,
    ReviewFinding,
    VerificationState,
)

_LABEL_SCORE = {"high": 0.8, "medium": 0.6, "low": 0.4}
_SEVERITY_RANK = {"info": 1, "low": 2, "medium": 3, "high": 4, "critical": 5}
_SEVERITY_WEIGHTS = {"critical": 25.0, "high": 15.0, "medium": 8.0, "low": 3.0, "info": 1.0}
_TITLE_TOKEN_RE = re.compile(r"[a-z0-9_]+")


def normalized_title_tokens(title: str) -> str:
    return " ".join(tok for tok in _TITLE_TOKEN_RE.findall(title.lower()) if len(tok) >= 3)


def finding_fingerprint(finding: ReviewFinding) -> str:
    """Stable identity for a finding independent of line numbers and run IDs."""
    raw = f"{finding.file_path}:{finding.category}:{normalized_title_tokens(finding.title)}".encode()
    return hashlib.sha256(raw).hexdigest()[:24]


def _label_from_score(score: float) -> Literal["high", "medium", "low"]:
    if score >= 0.8:
        return "high"
    if score >= 0.55:
        return "medium"
    return "low"


def _severity_max(a: str, b: str) -> Any:
    return a if _SEVERITY_RANK[a] >= _SEVERITY_RANK[b] else b


def apply_consensus(
    findings: list[ReviewFinding],
    *,
    known_false_positives: set[str] | None = None,
) -> list[ReviewFinding]:
    """Calculate final status/confidence/severity for deduplicated, evidence-validated findings.

    Rules:
    - Only deterministic scanner findings can be CONFIRMED.
    - AI findings become LIKELY only after evidence validation; otherwise NEEDS_VALIDATION.
    - Known repository false positives are marked FALSE_POSITIVE with low confidence.
    - Conflicting agent severities keep the highest severity and record the disagreement.
    """
    known = known_false_positives or set()
    out: list[ReviewFinding] = []
    for original in findings:
        finding = original.model_copy(deep=True)
        agents: list[str] = []
        for name in [finding.agent, *finding.agents]:
            if name and name not in agents:
                agents.append(name)
        finding.agents = agents
        finding.agent_opinions = list(finding.agent_opinions) or [
            AgentOpinion(
                agent=name,
                severity=finding.severity,
                confidence_label=finding.confidence_label,
                confidence_score=_LABEL_SCORE.get(finding.confidence_label, 0.5),
            )
            for name in (agents or ["core"])
        ]

        if finding.provenance == ProvenanceLabel.CONFIRMED_SCANNER_FINDING:
            finding.status = FindingStatus.CONFIRMED
            finding.verification_state = VerificationState.SCANNER_VERIFIED
            finding.confidence_label = "high"
            finding.confidence_score = max(finding.confidence_score, 0.98)
            if "scanner" not in finding.agents:
                finding.agents.append("scanner")
            out.append(finding)
            continue

        if finding_fingerprint(finding) in known:
            finding.status = FindingStatus.FALSE_POSITIVE
            finding.confidence_label = "low"
            finding.confidence_score = 0.05
            finding.consensus_note = "Matched repository false-positive memory."
            out.append(finding)
            continue

        opinions = finding.agent_opinions
        severities = {op.severity for op in opinions}
        final_severity = finding.severity
        for op in opinions:
            final_severity = _severity_max(final_severity, op.severity)
        finding.severity = final_severity
        notes: list[str] = []
        if len(severities) > 1:
            ordered = sorted(severities, key=lambda s: _SEVERITY_RANK[s])
            notes.append(f"Agents disagreed on severity ({', '.join(ordered)}); kept highest.")

        scores = [op.confidence_score or _LABEL_SCORE.get(op.confidence_label, 0.5) for op in opinions]
        score = sum(scores) / len(scores)
        distinct_agents = len({op.agent for op in opinions})
        if distinct_agents > 1:
            score += 0.07 * (distinct_agents - 1)
            notes.append(f"Corroborated by {distinct_agents} agents.")
        if finding.verification_state == VerificationState.VERIFIED:
            score += 0.05
        manual = finding.provenance == ProvenanceLabel.REQUIRES_MANUAL_VERIFICATION
        if manual:
            score = min(score, 0.55)
            notes.append("Requires manual verification before any confirmation.")
        finding.confidence_score = round(max(0.05, min(score, 0.95)), 3)
        finding.confidence_label = _label_from_score(finding.confidence_score)
        if manual or finding.verification_state != VerificationState.VERIFIED:
            finding.status = FindingStatus.NEEDS_VALIDATION
        elif finding.confidence_score >= 0.55:
            finding.status = FindingStatus.LIKELY
        else:
            finding.status = FindingStatus.NEEDS_VALIDATION
        if notes:
            finding.consensus_note = " ".join(notes)[:500]
        out.append(finding)
    return out


def calculate_risk_score(findings: list[ReviewFinding]) -> float:
    """Risk score from non-false-positive findings weighted by confidence, capped at 100."""
    total = 0.0
    for finding in findings:
        if finding.status == FindingStatus.FALSE_POSITIVE:
            continue
        weight = _SEVERITY_WEIGHTS.get(finding.severity, 1.0)
        confidence = finding.confidence_score if finding.confidence_score > 0 else 0.5
        total += weight * (0.5 + 0.5 * confidence)
    return round(min(100.0, total), 1)


def severity_distribution(findings: list[ReviewFinding]) -> dict[str, int]:
    """Count findings per severity, including zeros for stable dashboard charts."""
    distribution = {level: 0 for level in ("critical", "high", "medium", "low", "info")}
    for finding in findings:
        if finding.status == FindingStatus.FALSE_POSITIVE:
            continue
        distribution[finding.severity] = distribution.get(finding.severity, 0) + 1
    return distribution
