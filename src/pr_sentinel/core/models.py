"""Canonical provider-independent domain models for PR Sentinel (`core/`)."""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, Field, model_validator


class FileStatus(StrEnum):
    """Explicit processing state assigned to every changed file (zero silent skips)."""

    REVIEWED = "REVIEWED"
    EXCLUDED = "EXCLUDED"
    FAILED = "FAILED"
    PENDING = "PENDING"


class FileClassification(StrEnum):
    """Deterministic file category used for exclusion and scanner routing."""

    SOURCE = "source"
    TEST = "test"
    CONFIG = "config"
    DOCS = "docs"
    LOCKFILE = "lockfile"
    GENERATED = "generated"
    VENDORED = "vendored"
    BINARY = "binary"
    SENSITIVE = "sensitive"
    OVERSIZED_ASSET = "oversized_asset"
    UNKNOWN = "unknown"


class ProvenanceLabel(StrEnum):
    """Canonical finding provenance labels (DEC-017)."""

    CONFIRMED_SCANNER_FINDING = "CONFIRMED_SCANNER_FINDING"
    AI_SUGGESTED_FINDING = "AI_SUGGESTED_FINDING"
    REQUIRES_MANUAL_VERIFICATION = "REQUIRES_MANUAL_VERIFICATION"


class VerificationState(StrEnum):
    """Evidence-validation status for a finding."""

    VERIFIED = "VERIFIED"
    UNVERIFIED_REJECTED = "UNVERIFIED_REJECTED"
    SCANNER_VERIFIED = "SCANNER_VERIFIED"
    MANUAL_CHECK_NEEDED = "MANUAL_CHECK_NEEDED"


Severity = Literal["critical", "high", "medium", "low", "info"]
ConfidenceLabel = Literal["high", "medium", "low"]
ConfidenceBasis = Literal[
    "deterministic_rule",
    "llm_heuristic_uncalibrated",
    "hybrid_corroborated",
]
FindingScope = Literal["changed_line", "context_line", "cross_file"]
FindingCategory = Literal[
    "runtime_bug",
    "logic_error",
    "type_null",
    "race_condition",
    "resource_memory",
    "performance",
    "error_handling",
    "api_misuse",
    "regression",
    "architecture",
    "test_quality",
    "cross_file",
    "maintainability",
    "missing_tests",
    "configuration",
    "security",
    "secret",
    "dependency",
]
ChangeType = Literal["added", "modified", "deleted", "renamed", "copied", "binary"]
ParseMode = Literal["tree_sitter", "text_fallback", "skipped"]
IngestionMode = Literal["api", "git_clone", "local_git", "patch_file"]
SymbolKind = Literal["function", "method", "class", "interface", "export", "import", "other"]
ScannerStatus = Literal["SCANNED", "SKIPPED", "FAILED", "NOT_INSTALLED", "DEGRADED", "NOT_APPLICABLE"]
RunStatus = Literal["PENDING", "RUNNING", "COMPLETED", "PARTIAL", "FAILED", "CANCELLED"]


class FindingStatus(StrEnum):
    """Evidence-backed verification status. Only deterministic verification can CONFIRM."""

    CONFIRMED = "CONFIRMED"
    LIKELY = "LIKELY"
    NEEDS_VALIDATION = "NEEDS_VALIDATION"
    FALSE_POSITIVE = "FALSE_POSITIVE"


class ReviewAgentName(StrEnum):
    """Specialized review agents in the Phase 2 autonomous engine."""

    SECURITY = "security"
    BUG_DETECTION = "bug_detection"
    ARCHITECTURE = "architecture"
    PERFORMANCE = "performance"
    TEST_QUALITY = "test_quality"


def utc_now_iso() -> str:
    return datetime.now(UTC).isoformat()


class RepositoryRef(BaseModel):
    """Normalized repository descriptor."""

    provider: str
    repo_id: str
    display_name: str
    default_branch: str = "main"
    clone_url: str | None = None


class ChangeRequest(BaseModel):
    """Normalized pull request / merge request / local diff range."""

    provider: str
    repo: RepositoryRef
    kind: Literal["pull_request", "merge_request", "local_diff"] = "pull_request"
    number: int | None = None
    title: str = ""
    description: str = ""
    author: str = ""
    base_ref: str = "main"
    head_ref: str = "HEAD"
    base_sha: str
    head_sha: str
    url: str | None = None


class DiffLine(BaseModel):
    """One line inside a unified diff hunk."""

    kind: Literal["context", "add", "delete"]
    content: str
    old_line: int | None = None
    new_line: int | None = None


class DiffHunk(BaseModel):
    """Parsed unified diff hunk with exact old/new line coordinates."""

    header: str
    old_start: int
    old_count: int
    new_start: int
    new_count: int
    lines: list[DiffLine] = Field(default_factory=list)

    def added_line_numbers(self) -> set[int]:
        return {ln.new_line for ln in self.lines if ln.kind == "add" and ln.new_line is not None}

    def deleted_line_numbers(self) -> set[int]:
        return {ln.old_line for ln in self.lines if ln.kind == "delete" and ln.old_line is not None}

    def context_new_line_numbers(self) -> set[int]:
        return {ln.new_line for ln in self.lines if ln.kind == "context" and ln.new_line is not None}

    def to_patch_text(self) -> str:
        prefix = {"context": " ", "add": "+", "delete": "-"}
        body = [f"{prefix[ln.kind]}{ln.content}" for ln in self.lines]
        return "\n".join([self.header, *body])


class FileDiff(BaseModel):
    """Normalized per-file diff and metadata."""

    file_path: str
    old_path: str | None = None
    change_type: ChangeType = "modified"
    is_binary: bool = False
    is_non_utf8: bool = False
    lines_added: int = 0
    lines_deleted: int = 0
    byte_size: int = 0
    hunks: list[DiffHunk] = Field(default_factory=list)
    full_content: str | None = None
    language: str = "unknown"
    raw_patch: str = ""

    @property
    def total_changed_lines(self) -> int:
        return self.lines_added + self.lines_deleted

    def changed_new_lines(self) -> set[int]:
        out: set[int] = set()
        for hunk in self.hunks:
            out.update(hunk.added_line_numbers())
        return out

    def visible_new_lines(self) -> set[int]:
        out: set[int] = set()
        for hunk in self.hunks:
            out.update(hunk.added_line_numbers())
            out.update(hunk.context_new_line_numbers())
        return out

    def to_patch_text(self) -> str:
        if self.hunks:
            return "\n".join(h.to_patch_text() for h in self.hunks)
        return self.raw_patch


class NormalizedDiff(BaseModel):
    """Complete canonical diff bundle produced by any GitProviderAdapter."""

    change: ChangeRequest
    files: list[FileDiff] = Field(default_factory=list)
    diff_sha256: str = ""
    ingestion_mode: IngestionMode = "local_git"
    warnings: list[str] = Field(default_factory=list)


class FileStatusEntry(BaseModel):
    """Ledger entry guaranteeing explicit accounting for every changed file."""

    file_path: str
    old_path: str | None = None
    change_type: ChangeType = "modified"
    classification: FileClassification = FileClassification.UNKNOWN
    language: str = "unknown"
    parse_mode: ParseMode = "skipped"
    status: FileStatus = FileStatus.PENDING
    reason_code: str | None = None
    reason_detail: str | None = None
    lines_added: int = 0
    lines_deleted: int = 0
    llm_eligible: bool = True
    scanner_status: ScannerStatus = "NOT_APPLICABLE"
    batch_ids: list[str] = Field(default_factory=list)
    updated_at: str = Field(default_factory=utc_now_iso)

    @model_validator(mode="after")
    def _require_reason_when_excluded_or_failed(self) -> FileStatusEntry:
        if self.status in (FileStatus.EXCLUDED, FileStatus.FAILED) and not self.reason_code:
            raise ValueError(f"reason_code is required when status={self.status.value}")
        return self


class SymbolInfo(BaseModel):
    """AST/CST-extracted symbol metadata covering a file or changed span."""

    name: str
    kind: SymbolKind
    line_start: int
    line_end: int
    signature: str = ""
    body_excerpt: str = ""
    changed: bool = False


class DependencyEdge(BaseModel):
    """Directed lightweight dependency edge between files/modules."""

    source_file: str
    target_file: str
    kind: Literal["import", "call", "test_pair", "config_ref", "shared_symbol"]
    symbol: str = ""


class InterfaceContractDigest(BaseModel):
    """Compact summary of exported/modified interfaces for cross-file analysis."""

    file_path: str
    symbols: list[SymbolInfo] = Field(default_factory=list)
    related_callers: list[str] = Field(default_factory=list)
    summary: str = ""


class ChangeGroup(BaseModel):
    """Logical cluster of related files/symbols reviewed together."""

    group_id: str
    label: str
    file_paths: list[str]
    cross_group_refs: list[str] = Field(default_factory=list)


class BatchFileSlice(BaseModel):
    """One file (or AST-bounded split slice) placed inside a review batch."""

    file_path: str
    content: str
    language: str = "unknown"
    split_part: int = 1
    split_total: int = 1
    symbols: list[str] = Field(default_factory=list)
    related_context: list[str] = Field(default_factory=list)


class ReviewBatch(BaseModel):
    """Token-budgeted, context-aware unit of work sent to a ModelProvider."""

    batch_id: str
    group_id: str
    batch_kind: Literal["individual", "cross_file"] = "individual"
    files: list[BatchFileSlice] = Field(default_factory=list)
    file_paths: list[str] = Field(default_factory=list)
    token_estimate: int = 0
    input_hash: str = ""
    contract_digests: list[InterfaceContractDigest] = Field(default_factory=list)


class RelatedLocation(BaseModel):
    """Secondary location referenced by a cross-file finding."""

    file_path: str
    line_start: int
    line_end: int
    role: str = "related"


class AgentOpinion(BaseModel):
    """One review agent's opinion about a finding cluster."""

    agent: str
    severity: Severity
    confidence_label: ConfidenceLabel
    confidence_score: float = Field(default=0.5, ge=0.0, le=1.0)
    note: str = ""


class ReviewFinding(BaseModel):
    """Canonical evidence-backed finding schema with multi-agent consensus metadata."""

    finding_id: str
    category: FindingCategory
    title: str = Field(max_length=160)
    description: str
    file_path: str
    line_start: int = Field(ge=1)
    line_end: int = Field(ge=1)
    scope: FindingScope = "changed_line"
    related_locations: list[RelatedLocation] = Field(default_factory=list)
    evidence_snippet: str
    why_it_matters: str
    severity: Severity
    confidence_label: ConfidenceLabel
    confidence_basis: ConfidenceBasis = "llm_heuristic_uncalibrated"
    suggested_remediation: str = ""
    provenance: ProvenanceLabel
    verification_state: VerificationState
    source_tools: list[str] = Field(default_factory=list)
    rule_id: str | None = None
    cwe_id: str | None = None
    merged_count: int = Field(default=1, ge=1)
    ai_enrichment: str | None = None
    # Phase 2 evidence and consensus fields.
    agent: str = "core"
    agents: list[str] = Field(default_factory=list)
    agent_opinions: list[AgentOpinion] = Field(default_factory=list)
    status: FindingStatus = FindingStatus.LIKELY
    confidence_score: float = Field(default=0.5, ge=0.0, le=1.0)
    root_cause: str = ""
    impact: str = ""
    validation_method: str = ""
    related_tests: list[str] = Field(default_factory=list)
    consensus_note: str = ""

    @model_validator(mode="after")
    def _validate_range_and_provenance(self) -> ReviewFinding:
        if self.line_end < self.line_start:
            raise ValueError(f"line_end ({self.line_end}) must be >= line_start ({self.line_start})")
        if self.provenance == ProvenanceLabel.CONFIRMED_SCANNER_FINDING and not self.source_tools:
            raise ValueError("CONFIRMED_SCANNER_FINDING must record at least one source tool")
        if self.status == FindingStatus.CONFIRMED and self.provenance != ProvenanceLabel.CONFIRMED_SCANNER_FINDING:
            raise ValueError("CONFIRMED requires deterministic scanner verification, not AI-only output")
        if self.status == FindingStatus.CONFIRMED and self.verification_state not in (
            VerificationState.VERIFIED,
            VerificationState.SCANNER_VERIFIED,
        ):
            raise ValueError("CONFIRMED requires VERIFIED or SCANNER_VERIFIED verification_state")
        return self


class RejectedFinding(BaseModel):
    """Quarantined finding that failed schema, path, line, or snippet validation."""

    rejection_id: str
    batch_id: str
    raw_file_path: str = ""
    raw_line_start: int | None = None
    raw_title: str = ""
    reason: Literal[
        "missing_file",
        "line_out_of_bounds",
        "snippet_mismatch",
        "schema_invalid",
        "suppressed_rule",
        "suppressed_path",
        "prompt_injection_filtered",
    ]
    detail: str = ""
    created_at: str = Field(default_factory=utc_now_iso)


class ScannerExecutionRecord(BaseModel):
    """Audit record for a deterministic security scanner execution."""

    tool_name: str
    tool_version: str = "unknown"
    ruleset_ref: str = ""
    status: ScannerStatus
    duration_ms: int = 0
    findings_count: int = 0
    error_summary: str = ""


class BatchExecutionRecord(BaseModel):
    """Checkpoint state for one review batch."""

    batch_id: str
    group_id: str
    batch_kind: Literal["individual", "cross_file"] = "individual"
    input_hash: str
    token_estimate: int = 0
    tokens_in: int = 0
    tokens_out: int = 0
    status: Literal["PENDING", "RUNNING", "SUCCEEDED", "FAILED", "SKIPPED"] = "PENDING"
    attempts: int = 0
    latency_ms: int | None = None
    error_code: str | None = None
    error_detail: str | None = None


class CompletenessSummary(BaseModel):
    """Transparent completeness accounting — never blends exclusions into review coverage."""

    total_files: int
    reviewed_files: int
    excluded_files: int
    failed_files: int
    pending_files: int
    reviewable_files: int
    accounted_pct: float
    processed_pct: float
    reviewed_pct: float
    excluded_by_reason: dict[str, int] = Field(default_factory=dict)
    failed_by_reason: dict[str, int] = Field(default_factory=dict)


class ResourceMetrics(BaseModel):
    """Measured runtime resource & usage metadata for one review run."""

    wall_time_s: float = 0.0
    inference_time_s: float = 0.0
    tokens_in: int = 0
    tokens_out: int = 0
    tokens_estimated: bool = False
    peak_rss_mb: float | None = None
    retries_total: int = 0
    batches_total: int = 0
    batches_succeeded: int = 0
    batches_failed: int = 0
    duplicates_merged: int = 0
    evidence_rejected: int = 0
    circuit_breaker_tripped: bool = False
    estimated_cost_usd: float = 0.0


class AgentTimelineEvent(BaseModel):
    """Ordered execution timeline event emitted by an agent or orchestrator."""

    timestamp: str = Field(default_factory=utc_now_iso)
    stage: str
    detail: str = ""
    agent: str | None = None
    batch_id: str | None = None
    duration_ms: int | None = None


class AgentExecutionRecord(BaseModel):
    """Per-agent execution summary, usage, and timeline."""

    agent: str
    status: Literal["PENDING", "RUNNING", "SUCCEEDED", "FAILED", "SKIPPED", "CANCELLED"] = "PENDING"
    batches_total: int = 0
    batches_completed: int = 0
    findings_raw: int = 0
    findings_retained: int = 0
    tokens_in: int = 0
    tokens_out: int = 0
    latency_ms: int = 0
    started_at: str = Field(default_factory=utc_now_iso)
    finished_at: str | None = None
    error: str = ""
    timeline: list[AgentTimelineEvent] = Field(default_factory=list)


class InvestigationEvidence(BaseModel):
    """One piece of code, call-site, or test evidence in a root-cause report."""

    kind: Literal["code_context", "enclosing_function", "call_site", "related_test", "diff_hunk"]
    file_path: str
    line_start: int = 1
    line_end: int = 1
    excerpt: str = ""
    relation: str = ""


class RootCauseInvestigation(BaseModel):
    """Bounded, evidence-backed root-cause investigation for one finding."""

    investigation_id: str
    finding_id: str
    status: Literal["VALIDATED", "PARTIAL", "INCONCLUSIVE"] = "INCONCLUSIVE"
    title: str
    root_cause: str = ""
    impact: str = ""
    conclusion: str = ""
    evidence: list[InvestigationEvidence] = Field(default_factory=list)
    trace_steps: list[str] = Field(default_factory=list)
    related_tests: list[str] = Field(default_factory=list)
    callers: list[str] = Field(default_factory=list)
    depth_used: int = 0
    tokens_used: int = 0
    token_budget: int = 0
    created_at: str = Field(default_factory=utc_now_iso)


class FixProposal(BaseModel):
    """Safe AI-generated fix proposal with isolated validation and human approval gate."""

    proposal_id: str
    finding_id: str
    file_path: str
    status: Literal["PROPOSED", "VALIDATED", "TESTS_PASSED", "TESTS_FAILED", "REJECTED", "APPLIED", "NO_CHANGE"] = "PROPOSED"
    explanation: str = ""
    unified_diff: str = ""
    new_content: str | None = None
    base_sha256: str = ""
    test_command: list[str] = Field(default_factory=list)
    test_status: Literal["NOT_RUN", "PASSED", "FAILED", "SKIPPED"] = "NOT_RUN"
    test_output: str = ""
    regression_check: Literal["NOT_RUN", "PASSED", "FAILED", "SKIPPED"] = "NOT_RUN"
    dry_run: bool = True
    requires_approval: bool = True
    approved_by: str | None = None
    approved_at: str | None = None
    applied_at: str | None = None
    validation_error: str = ""
    created_at: str = Field(default_factory=utc_now_iso)


class RegressionIssue(BaseModel):
    """One deterministic regression risk detected against history, security, APIs, or tests."""

    issue_id: str
    kind: Literal["reintroduced_bug", "removed_security_check", "api_contract_change", "test_invalidation", "behavior_break"]
    severity: Severity
    file_path: str
    line_start: int = 1
    line_end: int = 1
    title: str
    description: str = ""
    evidence_snippet: str = ""
    related_tests: list[str] = Field(default_factory=list)
    fingerprint: str = ""
    status: FindingStatus = FindingStatus.NEEDS_VALIDATION
    confidence_score: float = Field(default=0.5, ge=0.0, le=1.0)
    created_at: str = Field(default_factory=utc_now_iso)


class RegressionAnalysis(BaseModel):
    """Summary of intelligent regression analysis for a review run."""

    summary: str = ""
    risk_level: Literal["none", "low", "medium", "high"] = "none"
    issues: list[RegressionIssue] = Field(default_factory=list)
    checks_run: dict[str, int] = Field(default_factory=dict)
    related_tests: list[str] = Field(default_factory=list)
    created_at: str = Field(default_factory=utc_now_iso)


class ReviewMemoryEntry(BaseModel):
    """Repository-scoped review memory record. No secrets or full PR content."""

    memory_id: str
    repo_key: str
    kind: Literal["finding", "accepted_fix", "rejected_suggestion", "false_positive", "history", "convention"]
    fingerprint: str = ""
    file_path: str | None = None
    category: str | None = None
    title: str = ""
    summary: str = ""
    payload: dict[str, Any] = Field(default_factory=dict)
    source_run_id: str | None = None
    created_at: str = Field(default_factory=utc_now_iso)
    expires_at: str | None = None


class ReviewResult(BaseModel):
    """Consolidated report emitted at the end of the 18-step pipeline."""

    schema_version: str = "1.0.0"
    run_id: str
    idempotency_key: str
    status: RunStatus
    partial: bool
    change: ChangeRequest
    model_provider: str
    model_name: str
    prompt_version: str = "v1.0"
    diff_sha256: str = ""
    ingestion_mode: str = "local_git"
    completeness: CompletenessSummary
    file_statuses: list[FileStatusEntry] = Field(default_factory=list)
    findings: list[ReviewFinding] = Field(default_factory=list)
    rejected_findings: list[RejectedFinding] = Field(default_factory=list)
    scanner_executions: list[ScannerExecutionRecord] = Field(default_factory=list)
    metrics: ResourceMetrics = Field(default_factory=ResourceMetrics)
    warnings: list[str] = Field(default_factory=list)
    risk_score: float = Field(default=0.0, ge=0.0, le=100.0)
    severity_distribution: dict[str, int] = Field(default_factory=dict)
    agent_runs: list[AgentExecutionRecord] = Field(default_factory=list)
    investigations: list[RootCauseInvestigation] = Field(default_factory=list)
    fix_proposals: list[FixProposal] = Field(default_factory=list)
    regression_analysis: RegressionAnalysis | None = None
    memory_applied: list[str] = Field(default_factory=list)
    security_disclaimer: str = (
        "Neither deterministic scanners nor AI code review guarantee complete vulnerability detection. "
        "Model confidence labels are uncalibrated ranking heuristics, not statistical probabilities."
    )
    started_at: str = Field(default_factory=utc_now_iso)
    finished_at: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)
