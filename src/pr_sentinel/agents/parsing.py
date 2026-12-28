"""Strict parsing of untrusted model finding output into canonical evidence fields."""

from __future__ import annotations

import hashlib
import re
from typing import Any

from jsonschema import Draft202012Validator

from pr_sentinel.core.diff_normalizer import sanitize_repo_path
from pr_sentinel.core.models import (
    FindingStatus,
    ProvenanceLabel,
    RejectedFinding,
    ReviewBatch,
    ReviewFinding,
    VerificationState,
)
from pr_sentinel.core.redaction import redact_secrets
from pr_sentinel.errors import SecurityPolicyError
from pr_sentinel.providers.llm.prompts import FINDING_BATCH_SCHEMA
from pr_sentinel.security.prompt_guard import sanitize_ai_text

_BATCH_VALIDATOR = Draft202012Validator(FINDING_BATCH_SCHEMA)
_CWE_RE = re.compile(r"^CWE-\d{1,5}$")
_LABEL_SCORE = {"high": 0.8, "medium": 0.6, "low": 0.4}


def model_finding_id(batch_id: str, item: dict[str, Any]) -> str:
    raw = f"{batch_id}:{item['file_path']}:{item['line_start']}:{item['category']}:{item['title']}".encode()
    return "ai-" + hashlib.sha256(raw).hexdigest()[:14]


def _safe_related_tests(raw: Any) -> list[str]:
    if not isinstance(raw, list):
        return []
    tests: list[str] = []
    for item in raw[:10]:
        if not isinstance(item, str):
            continue
        try:
            safe = sanitize_repo_path(item.strip())
        except SecurityPolicyError:
            continue
        if safe and safe not in tests:
            tests.append(safe[:300])
    return tests


def parse_model_findings(
    batch: ReviewBatch,
    parsed_json: dict[str, Any],
    *,
    agent: str = "core",
    source_tools: list[str] | None = None,
) -> tuple[list[ReviewFinding], list[RejectedFinding]]:
    """Validate structured model output strictly against JSON Schema and domain rules."""
    errors = list(_BATCH_VALIDATOR.iter_errors(parsed_json))
    if errors:
        return [], [
            RejectedFinding(
                rejection_id="rej-schema-" + hashlib.sha256(f"{batch.batch_id}:{errors[0].message}".encode()).hexdigest()[:10],
                batch_id=batch.batch_id,
                reason="schema_invalid",
                detail=redact_secrets(errors[0].message)[:300],
            )
        ]

    findings: list[ReviewFinding] = []
    rejected: list[RejectedFinding] = []
    for raw in parsed_json.get("findings", []):
        try:
            line_start = int(raw["line_start"])
            line_end = int(raw["line_end"])
            if line_end < line_start:
                raise ValueError(f"line_end ({line_end}) < line_start ({line_start})")
            needs_manual = bool(raw.get("requires_manual_verification", False))
            provenance = (
                ProvenanceLabel.REQUIRES_MANUAL_VERIFICATION
                if needs_manual
                else ProvenanceLabel.AI_SUGGESTED_FINDING
            )
            raw_path = str(raw["file_path"]).replace("\\", "/").strip()
            if raw_path.startswith("./"):
                raw_path = raw_path[2:]
            raw_cwe = str(raw.get("cwe_id") or "").strip().upper()
            cwe_id = raw_cwe if _CWE_RE.match(raw_cwe) else None
            description = sanitize_ai_text(str(raw["description"]))[:4_000]
            why = sanitize_ai_text(str(raw["why_it_matters"]))[:2_000]
            recommended = str(raw.get("recommended_fix") or raw.get("suggested_remediation", ""))
            label = raw["confidence_label"]
            finding = ReviewFinding(
                finding_id=model_finding_id(batch.batch_id, raw),
                category=raw["category"],
                title=sanitize_ai_text(str(raw["title"]))[:160],
                description=description,
                file_path=raw_path,
                line_start=line_start,
                line_end=line_end,
                evidence_snippet=redact_secrets(str(raw["evidence_snippet"]))[:4_000],
                why_it_matters=why,
                severity=raw["severity"],
                confidence_label=label,
                confidence_basis="llm_heuristic_uncalibrated",
                confidence_score=_LABEL_SCORE.get(str(label), 0.5),
                suggested_remediation=sanitize_ai_text(recommended)[:4_000],
                root_cause=sanitize_ai_text(str(raw.get("root_cause") or description))[:2_000],
                impact=sanitize_ai_text(str(raw.get("impact") or why))[:2_000],
                validation_method=sanitize_ai_text(
                    str(
                        raw.get("validation_method")
                        or "Review the cited evidence in context and run related tests; model output is not runtime proof."
                    )
                )[:2_000],
                related_tests=_safe_related_tests(raw.get("related_tests")),
                provenance=provenance,
                verification_state=(
                    VerificationState.MANUAL_CHECK_NEEDED
                    if needs_manual
                    else VerificationState.VERIFIED
                ),
                status=FindingStatus.NEEDS_VALIDATION,
                source_tools=list(source_tools) if source_tools else [f"llm:{batch.batch_kind}"],
                agent=agent,
                agents=[agent],
                cwe_id=cwe_id,
            )
            findings.append(finding)
        except (KeyError, TypeError, ValueError) as exc:
            rejected.append(
                RejectedFinding(
                    rejection_id="rej-item-" + hashlib.sha256(f"{batch.batch_id}:{exc}".encode()).hexdigest()[:10],
                    batch_id=batch.batch_id,
                    raw_file_path=str(raw.get("file_path", "")),
                    raw_title=str(raw.get("title", ""))[:120],
                    reason="schema_invalid",
                    detail=redact_secrets(str(exc))[:300],
                )
            )
    return findings, rejected
