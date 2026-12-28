"""Domain models for the PR Sentinel Auto-Fix Engine."""

from __future__ import annotations

from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, Field

from pr_sentinel.core.models import Severity, utc_now_iso


class FixStatus(StrEnum):
    """Lifecycle states for a generated auto-fix proposal."""

    PENDING = "PENDING"
    GENERATED = "GENERATED"
    VALIDATING = "VALIDATING"
    VALIDATED = "VALIDATED"
    VALIDATION_FAILED = "VALIDATION_FAILED"
    APPLIED = "APPLIED"
    REJECTED = "REJECTED"


RiskLevel = Literal["low", "medium", "high", "critical"]
ValidationStepStatus = Literal["PASSED", "FAILED", "SKIPPED", "UNAVAILABLE"]
AuditAction = Literal["GENERATE", "REGENERATE", "VALIDATE", "APPLY", "REJECT"]


class ValidationStepResult(BaseModel):
    """Result from one stage of the isolated validation pipeline."""

    step: str
    status: ValidationStepStatus
    duration_ms: int = 0
    command: str = ""
    summary: str = ""
    error_output: str = ""


class SideBySideFileDiff(BaseModel):
    """Original vs updated snapshot and unified diff for a single affected file."""

    file_path: str
    language: str = "unknown"
    original_code: str
    updated_code: str
    unified_diff: str
    lines_added: int = 0
    lines_deleted: int = 0


class FixQualityScore(BaseModel):
    """Heuristic quality assessment for a generated fix (NOT a correctness guarantee)."""

    correctness: float = Field(ge=0.0, le=100.0)
    test_impact: float = Field(ge=0.0, le=100.0)
    security_impact: float = Field(ge=0.0, le=100.0)
    complexity_score: float = Field(ge=0.0, le=100.0)
    regression_risk: RiskLevel = "medium"
    confidence_score: float = Field(ge=0.0, le=100.0)
    uncalibrated_estimate: bool = True
    disclaimer: str = (
        "Heuristic confidence score only — not a statistical probability or guarantee of correctness. "
        "Review the diff and validation evidence before applying."
    )
    rationale: list[str] = Field(default_factory=list)


class BaselineComparison(BaseModel):
    """Comparison of validation outcomes between unpatched baseline and patched sandbox."""

    baseline_passed: bool = True
    patched_passed: bool = False
    new_failures: list[str] = Field(default_factory=list)
    resolved_issues: list[str] = Field(default_factory=list)
    pre_existing_failures: list[str] = Field(default_factory=list)


class FixProposal(BaseModel):
    """Complete auto-fix proposal with root cause, diff, validation, quality, and cost metadata."""

    fix_id: str
    run_id: str
    finding_id: str
    finding_title: str = ""
    category: str = ""
    severity: Severity = "medium"
    language: str = "unknown"
    status: FixStatus = FixStatus.GENERATED
    root_cause: str
    rationale: str
    risk_level: RiskLevel = "medium"
    risk_reasons: list[str] = Field(default_factory=list)
    affected_files: list[str] = Field(default_factory=list)
    original_code: str = ""
    updated_code: str = ""
    original_sha256: str = ""
    patch_sha256: str = ""
    unified_diff: str = ""
    side_by_side: list[SideBySideFileDiff] = Field(default_factory=list)
    validation_steps: list[ValidationStepResult] = Field(default_factory=list)
    baseline_comparison: BaselineComparison | None = None
    quality: FixQualityScore | None = None
    provider_id: str = ""
    model_name: str = ""
    tokens_in: int = 0
    tokens_out: int = 0
    estimated_cost_usd: float = 0.0
    generation_ms: int = 0
    validation_ms: int = 0
    attempt: int = 1
    cache_hit: bool = False
    error_detail: str = ""
    injection_signals_count: int = 0
    approval_required: bool = True
    created_at: str = Field(default_factory=utc_now_iso)
    updated_at: str = Field(default_factory=utc_now_iso)
    metadata: dict[str, Any] = Field(default_factory=dict)


class FixAuditEntry(BaseModel):
    """Immutable audit log entry tracking every generated, validated, applied, or rejected patch."""

    audit_id: str
    fix_id: str
    run_id: str
    action: AuditAction
    actor: str = "developer"
    status: str
    patch_sha256: str = ""
    detail: str = ""
    created_at: str = Field(default_factory=utc_now_iso)


class AutoFixMetrics(BaseModel):
    """Aggregated operational KPIs for the Auto-Fix Dashboard."""

    issues_detected: int = 0
    fixes_generated: int = 0
    fixes_validated: int = 0
    fixes_applied: int = 0
    fixes_rejected: int = 0
    failed_validations: int = 0
    success_rate_pct: float = 0.0
    avg_validation_ms: float = 0.0
    total_tokens_in: int = 0
    total_tokens_out: int = 0
    total_estimated_cost_usd: float = 0.0
    cache_hits: int = 0
