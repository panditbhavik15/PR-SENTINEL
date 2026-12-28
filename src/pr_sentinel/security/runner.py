"""Hybrid deterministic security scanner orchestrator."""

from __future__ import annotations

from pathlib import Path

from pr_sentinel.core.models import FileDiff, ReviewFinding, ScannerExecutionRecord
from pr_sentinel.core.redaction import redact_secrets
from pr_sentinel.security.base import SecurityScannerAdapter
from pr_sentinel.security.scanners import (
    GitleaksAdapter,
    OpengrepAdapter,
    OsvScannerAdapter,
    run_builtin_diff_scanner,
)


def default_scanners(opengrep_rules_path: str | None = None) -> list[SecurityScannerAdapter]:
    return [
        GitleaksAdapter(),
        OsvScannerAdapter(),
        OpengrepAdapter(rules_path=opengrep_rules_path),
    ]


def run_security_scanners(
    diffs: list[FileDiff],
    *,
    workspace: Path | None,
    scanners: list[SecurityScannerAdapter] | None = None,
    timeout_s: float = 180.0,
) -> tuple[list[ReviewFinding], list[ScannerExecutionRecord], list[str]]:
    """Run builtin diff checks + external OSS scanners. Never silently reports clean on failure!"""
    all_findings: list[ReviewFinding] = []
    records: list[ScannerExecutionRecord] = []
    warnings: list[str] = []

    builtin = run_builtin_diff_scanner(diffs)
    all_findings.extend(builtin.findings)
    records.append(
        ScannerExecutionRecord(
            tool_name=builtin.tool_name,
            tool_version=builtin.tool_version,
            ruleset_ref=builtin.ruleset_ref,
            status=builtin.status,
            duration_ms=builtin.duration_ms,
            findings_count=len(builtin.findings),
        )
    )

    target_paths = [d.file_path for d in diffs]
    for scanner in default_scanners() if scanners is None else scanners:
        try:
            res = scanner.scan(workspace, target_paths, timeout_s=timeout_s)
        except Exception as exc:  # one broken adapter must never crash the whole review
            tool_name = getattr(scanner, "tool_name", type(scanner).__name__)
            message = redact_secrets(str(exc))[:300]
            records.append(
                ScannerExecutionRecord(
                    tool_name=str(tool_name),
                    status="FAILED",
                    error_summary=message,
                )
            )
            warnings.append(
                f"Security scanner {tool_name!r} status=FAILED: {message}. "
                "Do NOT interpret zero findings from this scanner as a clean security bill."
            )
            continue
        all_findings.extend(res.findings)
        records.append(
            ScannerExecutionRecord(
                tool_name=res.tool_name,
                tool_version=res.tool_version,
                ruleset_ref=res.ruleset_ref,
                status=res.status,
                duration_ms=res.duration_ms,
                findings_count=len(res.findings),
                error_summary=res.error_summary,
            )
        )
        if res.status in ("NOT_INSTALLED", "FAILED", "DEGRADED", "SKIPPED"):
            warnings.append(
                f"Security scanner {res.tool_name!r} status={res.status}: {res.error_summary or 'did not complete'}. "
                "Do NOT interpret zero findings from this scanner as a clean security bill."
            )

    return all_findings, records, warnings
