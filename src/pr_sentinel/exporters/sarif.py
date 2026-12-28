"""OASIS SARIF 2.1.0 exporter (+ GitLab Code Climate JSON formatter)."""

from __future__ import annotations

import json
from typing import Any
from urllib.parse import quote

from pr_sentinel import __version__
from pr_sentinel.core.models import ReviewResult

SARIF_SCHEMA_URL = "https://docs.oasis-open.org/sarif/sarif/v2.1.0/errata01/os/schemas/sarif-schema-2.1.0.json"

_SARIF_LEVEL = {
    "critical": "error",
    "high": "error",
    "medium": "warning",
    "low": "note",
    "info": "note",
}

_CC_SEVERITY = {
    "critical": "blocker",
    "high": "critical",
    "medium": "major",
    "low": "minor",
    "info": "info",
}


def export_sarif(result: ReviewResult, *, security_only: bool = False) -> str:
    """Export findings as OASIS SARIF 2.1.0 JSON for GitHub Code Scanning / GitLab Security."""
    selected = (
        [f for f in result.findings if f.category in ("security", "secret", "dependency")]
        if security_only
        else list(result.findings)
    )

    rules_map: dict[str, dict[str, Any]] = {}
    sarif_results: list[dict[str, Any]] = []

    for f in selected:
        rule_id = f.rule_id or f"pr-sentinel.{f.category}"
        if rule_id not in rules_map:
            rules_map[rule_id] = {
                "id": rule_id,
                "name": f.category,
                "shortDescription": {"text": f.title[:120]},
                "properties": {
                    "tags": [f.category, f.provenance.value],
                },
            }
        sarif_results.append(
            {
                "ruleId": rule_id,
                "level": _SARIF_LEVEL.get(f.severity, "warning"),
                "message": {"text": f"[{f.provenance.value}] {f.title}: {f.description}"},
                "locations": [
                    {
                        "physicalLocation": {
                            "artifactLocation": {"uri": quote(f.file_path, safe="/")},
                            "region": {
                                "startLine": f.line_start,
                                "endLine": f.line_end,
                                "snippet": {"text": f.evidence_snippet[:500]},
                            },
                        }
                    }
                ],
                "properties": {
                    "finding_id": f.finding_id,
                    "severity": f.severity,
                    "provenance": f.provenance.value,
                    "verification_state": f.verification_state.value,
                    "confidence_label": f.confidence_label,
                    "confidence_basis": f.confidence_basis,
                    "source_tools": f.source_tools,
                    "cwe_id": f.cwe_id,
                    "scope": f.scope,
                },
            }
        )

    sarif_doc: dict[str, Any] = {
        "$schema": SARIF_SCHEMA_URL,
        "version": "2.1.0",
        "runs": [
            {
                "tool": {
                    "driver": {
                        "name": "PR Sentinel",
                        "version": __version__,
                        "informationUri": "https://github.com/panditbhavik15/PR-SENTINEL",
                        "rules": [rules_map[k] for k in sorted(rules_map)],
                    }
                },
                "results": sarif_results,
                "properties": {
                    "run_id": result.run_id,
                    "partial": result.partial,
                    "completeness": result.completeness.model_dump(mode="json"),
                    "security_disclaimer": result.security_disclaimer,
                },
            }
        ],
    }
    return json.dumps(sarif_doc, indent=2, ensure_ascii=False) + "\n"


def export_gitlab_code_climate(result: ReviewResult) -> str:
    """Export findings in GitLab Code Quality (Code Climate) JSON format."""
    issues = [
        {
            "description": f"[{f.provenance.value}] {f.title}",
            "check_name": f.rule_id or f"pr-sentinel.{f.category}",
            "fingerprint": f.finding_id,
            "severity": _CC_SEVERITY.get(f.severity, "major"),
            "location": {
                "path": f.file_path,
                "lines": {"begin": f.line_start, "end": f.line_end},
            },
        }
        for f in result.findings
    ]
    return json.dumps(issues, indent=2, ensure_ascii=False) + "\n"
