"""Repository-scoped review memory helpers (redacted, expiring, isolated)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from pr_sentinel.agents.consensus import finding_fingerprint
from pr_sentinel.core.models import ReviewResult
from pr_sentinel.core.redaction import redact_secrets, sanitize_outbound_markdown


def memory_repo_key(provider: str, repo_ref: str) -> str:
    """Stable repository namespace key."""
    return f"{provider}:{repo_ref}"


@dataclass
class MemoryContext:
    """Bounded, redacted memory loaded before a review."""

    repo_key: str = ""
    known_false_positives: set[str] = field(default_factory=set)
    previous_findings: list[dict[str, Any]] = field(default_factory=list)
    accepted_fixes: list[dict[str, Any]] = field(default_factory=list)
    conventions: str = ""
    applied_memory_ids: list[str] = field(default_factory=list)

    def prompt_text(self) -> str:
        parts: list[str] = []
        if self.conventions:
            parts.append("Repository coding conventions:\n" + self.conventions)
        if self.previous_findings:
            titles = [str(item.get("title", "")) for item in self.previous_findings[:12] if item.get("title")]
            if titles:
                parts.append("Previous review findings: " + "; ".join(titles))
        if self.accepted_fixes:
            summaries = [str(item.get("summary", "")) for item in self.accepted_fixes[:8] if item.get("summary")]
            if summaries:
                parts.append("Previously accepted fixes: " + "; ".join(summaries))
        return "\n".join(parts)[:3_000]


def load_memory_context(store: Any, repo_key: str) -> MemoryContext:
    """Load non-expired memory for one repository only."""
    ctx = MemoryContext(repo_key=repo_key)
    if store is None or not hasattr(store, "list_memory"):
        return ctx
    try:
        entries = store.list_memory(repo_key, limit=200)
    except Exception:
        return ctx
    convention_parts: list[str] = []
    for entry in entries:
        kind = entry.kind
        if kind == "false_positive":
            if entry.fingerprint:
                ctx.known_false_positives.add(entry.fingerprint)
        elif kind == "finding":
            ctx.previous_findings.append(
                {
                    "fingerprint": entry.fingerprint,
                    "file_path": entry.file_path,
                    "category": entry.category,
                    "title": entry.title,
                    "severity": entry.payload.get("severity", ""),
                }
            )
        elif kind == "accepted_fix":
            ctx.accepted_fixes.append(
                {
                    "fingerprint": entry.fingerprint,
                    "file_path": entry.file_path,
                    "title": entry.title,
                    "summary": entry.summary,
                    "evidence_snippet": str(entry.payload.get("evidence_snippet", "")),
                }
            )
        elif kind == "convention":
            if entry.summary:
                convention_parts.append(entry.summary)
        if kind in ("false_positive", "accepted_fix", "convention"):
            ctx.applied_memory_ids.append(entry.memory_id)
    ctx.conventions = "\n".join(convention_parts)[:2_000]
    return ctx


def record_run_memory(store: Any, result: ReviewResult, *, repo_key: str, ttl_days: int = 90) -> None:
    """Store redacted review history and previous-finding fingerprints for one repo."""
    if store is None or not hasattr(store, "record_memory"):
        return
    summary = (
        f"Run {result.run_id}: status={result.status}, findings={len(result.findings)}, "
        f"risk={result.risk_score}"
    )
    store.record_memory(
        repo_key,
        "history",
        title=f"Review of {result.change.repo.display_name}",
        summary=summary,
        payload={"run_id": result.run_id, "head_sha": result.change.head_sha, "findings": len(result.findings)},
        source_run_id=result.run_id,
        ttl_days=ttl_days,
    )
    for finding in result.findings[:100]:
        store.record_memory(
            repo_key,
            "finding",
            fingerprint=finding_fingerprint(finding),
            file_path=finding.file_path,
            category=finding.category,
            title=sanitize_outbound_markdown(redact_secrets(finding.title))[:200],
            summary=redact_secrets(finding.why_it_matters)[:500],
            payload={
                "severity": finding.severity,
                "status": finding.status.value,
                "line_start": finding.line_start,
                "provenance": finding.provenance.value,
                "evidence_snippet": redact_secrets(finding.evidence_snippet)[:200],
            },
            source_run_id=result.run_id,
            ttl_days=ttl_days,
        )


def record_feedback_memory(
    store: Any,
    run_id: str,
    finding_id: str,
    verdict: str,
    note: str,
    *,
    ttl_days: int = 90,
) -> str | None:
    """Record user feedback for a finding as repository memory (redacted)."""
    if store is None or not hasattr(store, "get_result"):
        return None
    result = store.get_result(run_id)
    if result is None:
        return None
    finding = next((f for f in result.findings if f.finding_id == finding_id), None)
    if finding is None:
        return None
    repo_key = store.get_run_memory_key(run_id) or memory_repo_key(
        result.change.provider, result.change.repo.display_name
    )
    if verdict == "false_positive":
        kind = "false_positive"
    elif verdict in ("wont_fix", "duplicate"):
        kind = "rejected_suggestion"
    else:
        return None
    note_text = sanitize_outbound_markdown(redact_secrets(note))[:500]
    return str(
        store.record_memory(
            repo_key,
            kind,
            fingerprint=finding_fingerprint(finding),
            file_path=finding.file_path,
            category=finding.category,
            title=redact_secrets(finding.title)[:200],
            summary=note_text or f"Marked {verdict}",
            payload={"verdict": verdict, "finding_id": finding_id, "severity": finding.severity},
            source_run_id=run_id,
            ttl_days=ttl_days,
        )
    )


def record_accepted_fix_memory(
    store: Any,
    repo_key: str,
    *,
    finding_id: str,
    file_path: str,
    title: str,
    summary: str,
    fingerprint: str,
    source_run_id: str,
    evidence_snippet: str = "",
    ttl_days: int = 90,
) -> str | None:
    """Store a human-approved fix so future reviews can detect reintroductions."""
    if store is None or not hasattr(store, "record_memory"):
        return None
    return str(
        store.record_memory(
            repo_key,
            "accepted_fix",
            fingerprint=fingerprint,
            file_path=file_path,
            title=redact_secrets(title)[:200],
            summary=redact_secrets(summary)[:500],
            payload={
                "finding_id": finding_id,
                "approved": True,
                "evidence_snippet": redact_secrets(evidence_snippet)[:300],
            },
            source_run_id=source_run_id,
            ttl_days=ttl_days,
        )
    )
