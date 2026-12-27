"""Human-readable Markdown exporter with mandatory completeness ledger and provenance labels."""

from __future__ import annotations

from pr_sentinel.core.models import ReviewResult
from pr_sentinel.core.redaction import sanitize_outbound_markdown


def export_markdown(result: ReviewResult, *, idempotency_marker: str | None = None) -> str:
    """Render a transparent PR/MR review summary putting the File-Status Ledger first."""
    c = result.completeness
    lines: list[str] = []
    if idempotency_marker:
        lines.append(f"<!-- {idempotency_marker} -->")

    lines.extend(
        [
            f"# PR Sentinel Review — `{result.change.repo.display_name}`",
            "",
            f"- **Run ID:** `{result.run_id}` | **Status:** `{result.status}`"
            + (" *(PARTIAL — use `--resume`)*" if result.partial else ""),
            f"- **Target:** `{result.change.base_ref}..{result.change.head_ref}` (`{result.change.head_sha[:12]}`)",
            f"- **Model:** `{result.model_provider}` / `{result.model_name}` | **Ingestion:** `{result.ingestion_mode}`",
            f"- **Timing:** `{result.metrics.wall_time_s:.2f}s` | **Batches:** `{result.metrics.batches_succeeded}/{result.metrics.batches_total}` | **Duplicates merged:** `{result.metrics.duplicates_merged}` | **Rejected/suppressed:** `{result.metrics.evidence_rejected}`",
            "",
            "## File Processing Completeness Ledger (Zero Silent Skips)",
            "",
            "| Status | Count | Notes |",
            "|---|---:|---|",
            f"| `REVIEWED` | {c.reviewed_files} | {c.reviewed_pct:.1f}% of {c.reviewable_files} reviewable file(s) |",
            f"| `EXCLUDED` | {c.excluded_files} | {_fmt_reasons(c.excluded_by_reason)} |",
            f"| `FAILED` | {c.failed_files} | {_fmt_reasons(c.failed_by_reason)} |",
            f"| `PENDING` | {c.pending_files} | {'Resume with `--resume ' + result.run_id + '`' if c.pending_files else '—'} |",
            f"| **TOTAL** | **{c.total_files}** | Accounted: **{c.accounted_pct:.1f}%** · Processed cleanly: **{c.processed_pct:.1f}%** |",
            "",
        ]
    )

    if result.scanner_executions:
        lines.extend(["## Deterministic Security Scanners", "", "| Tool | Status | Version | Findings | Note |", "|---|---|---|---:|---|"])
        for sc in result.scanner_executions:
            note = sanitize_outbound_markdown(sc.error_summary or sc.ruleset_ref or "—")
            lines.append(f"| `{sc.tool_name}` | `{sc.status}` | `{sc.tool_version}` | {sc.findings_count} | {note} |")
        lines.append("")

    if result.findings:
        lines.extend([f"## Findings ({len(result.findings)})", ""])
        for idx, f in enumerate(result.findings, start=1):
            lines.extend(
                [
                    f"### {idx}. [{f.severity.upper()}] {sanitize_outbound_markdown(f.title)}",
                    f"- **Location:** `{f.file_path}:{f.line_start}`"
                    + (f"-{f.line_end}" if f.line_end != f.line_start else "")
                    + f" (`{f.scope}`)",
                    f"- **Provenance:** `{f.provenance.value}` | **Verification:** `{f.verification_state.value}` | **Sources:** `{', '.join(f.source_tools)}`",
                    f"- **Category:** `{f.category}` | **Confidence (uncalibrated):** `{f.confidence_label}` (`{f.confidence_basis}`)"
                    + (f" | **CWE:** `{f.cwe_id}`" if f.cwe_id else "")
                    + (f" | **Rule:** `{f.rule_id}`" if f.rule_id else ""),
                    f"- **Explanation:** {sanitize_outbound_markdown(f.description)}",
                    f"- **Why it matters:** {sanitize_outbound_markdown(f.why_it_matters)}",
                ]
            )
            if f.suggested_remediation:
                lines.append(f"- **Suggested remediation:** {sanitize_outbound_markdown(f.suggested_remediation)}")
            if f.ai_enrichment:
                lines.append(f"- **AI contextual note:** {sanitize_outbound_markdown(f.ai_enrichment)}")
            lines.extend(["", "```text", f.evidence_snippet, "```", ""])
    else:
        lines.extend(["## Findings (0)", "", "_No verified findings emitted for the reviewed scope._", ""])

    if result.warnings:
        lines.extend(["## Warnings & Limitations", ""])
        for w in result.warnings:
            lines.append(f"- {sanitize_outbound_markdown(w)}")
        lines.append("")

    lines.extend(["---", f"_{result.security_disclaimer}_", ""])
    return "\n".join(lines)


def _fmt_reasons(reasons: dict[str, int]) -> str:
    if not reasons:
        return "—"
    return ", ".join(f"`{k}`: {v}" for k, v in sorted(reasons.items()))
