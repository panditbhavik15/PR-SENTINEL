"""Domain models for Phase 5 Autonomous Repository Intelligence."""

from __future__ import annotations

from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, Field

from pr_sentinel.core.models import ReviewFinding, Severity, utc_now_iso


class RepoEventType(StrEnum):
    PR_OPENED = "pr_opened"
    PR_SYNCHRONIZE = "pr_synchronize"
    PR_FORCE_PUSH = "pr_force_push"
    PR_CLOSED = "pr_closed"
    PR_MERGED = "pr_merged"
    PR_REOPENED = "pr_reopened"
    PUSH = "push"
    WORKFLOW_FAILED = "workflow_failed"
    DEPENDENCY_CHANGED = "dependency_changed"
    SCHEDULED_SCAN = "scheduled_scan"
    MANUAL_SCAN = "manual_scan"


class AgentRole(StrEnum):
    COORDINATOR = "coordinator"
    REVIEW = "review"
    TESTING = "testing"
    SECURITY = "security"
    ARCHITECTURE = "architecture"
    FIX = "fix"


class RepoEvent(BaseModel):
    event_id: str
    provider: str = "github"
    repo_id: str
    event_type: RepoEventType
    pr_number: int | None = None
    base_ref: str = "main"
    head_ref: str = "HEAD"
    before_sha: str = ""
    after_sha: str = ""
    forced: bool = False
    workflow_name: str = ""
    changed_dependencies: list[str] = Field(default_factory=list)
    summary: str = ""
    should_analyze: bool = True
    metadata: dict[str, Any] = Field(default_factory=dict)
    received_at: str = Field(default_factory=utc_now_iso)


class IndexedSymbol(BaseModel):
    file_path: str
    name: str
    kind: str
    line_start: int
    line_end: int
    complexity: int = 1
    signature: str = ""
    docstring: str = ""


class RepoEndpoint(BaseModel):
    file_path: str
    method: str
    path: str
    handler: str = ""
    line: int = 1


class RepoSchemaModel(BaseModel):
    file_path: str
    name: str
    kind: str
    line: int = 1
    fields: list[str] = Field(default_factory=list)


class IndexedFile(BaseModel):
    repo_id: str
    file_path: str
    sha256: str
    language: str
    size_bytes: int
    is_test: bool = False
    line_count: int = 0
    max_complexity: int = 1
    imports: list[str] = Field(default_factory=list)
    endpoints: list[RepoEndpoint] = Field(default_factory=list)
    models: list[RepoSchemaModel] = Field(default_factory=list)
    symbols: list[IndexedSymbol] = Field(default_factory=list)
    search_text: str = ""


class RepoIndexSnapshot(BaseModel):
    repo_id: str
    total_files: int = 0
    indexed_files: int = 0
    skipped_unchanged: int = 0
    removed_files: int = 0
    languages: dict[str, int] = Field(default_factory=dict)
    directories: list[str] = Field(default_factory=list)
    total_symbols: int = 0
    dependency_edges: int = 0
    endpoints: list[RepoEndpoint] = Field(default_factory=list)
    models: list[RepoSchemaModel] = Field(default_factory=list)
    test_files: list[str] = Field(default_factory=list)
    dependency_manifests: list[str] = Field(default_factory=list)
    conventions: dict[str, Any] = Field(default_factory=dict)
    recent_commits: list[dict[str, str]] = Field(default_factory=list)
    indexed_at: str = Field(default_factory=utc_now_iso)


class SearchHit(BaseModel):
    file_path: str
    language: str
    score: float
    matched_symbols: list[str] = Field(default_factory=list)
    snippet: str = ""


class ChangeImpactReport(BaseModel):
    changed_files: list[str] = Field(default_factory=list)
    impacted_dependents: list[str] = Field(default_factory=list)
    impacted_endpoints: list[RepoEndpoint] = Field(default_factory=list)
    impacted_models: list[RepoSchemaModel] = Field(default_factory=list)
    related_tests: list[str] = Field(default_factory=list)
    files_missing_tests: list[str] = Field(default_factory=list)
    changed_dependencies: list[str] = Field(default_factory=list)
    dependency_cycles: list[list[str]] = Field(default_factory=list)
    high_coupling_modules: list[dict[str, Any]] = Field(default_factory=list)


class PrioritizedFinding(BaseModel):
    finding: ReviewFinding
    fingerprint: str
    priority_score: float = Field(ge=0.0, le=100.0)
    priority_tier: Literal["P0", "P1", "P2", "P3"]
    status: Literal["new", "persisting_debt"] = "new"
    score_breakdown: dict[str, float] = Field(default_factory=dict)


class Recommendation(BaseModel):
    rec_id: str
    workflow_id: str = ""
    repo_id: str = ""
    category: Literal[
        "missing_tests",
        "refactor_complexity",
        "vulnerable_dependency",
        "error_handling",
        "performance",
        "architecture",
        "ci_failure",
        "security",
    ]
    severity: Severity
    priority_score: float = Field(default=50.0, ge=0.0, le=100.0)
    title: str
    rationale: str
    evidence: str
    affected_files: list[str] = Field(default_factory=list)
    suggested_action: str
    source_agent: AgentRole = AgentRole.COORDINATOR
    created_at: str = Field(default_factory=utc_now_iso)


class RegressionReport(BaseModel):
    previous_sha: str = ""
    current_sha: str = ""
    newly_introduced: list[PrioritizedFinding] = Field(default_factory=list)
    persisting_debt: list[PrioritizedFinding] = Field(default_factory=list)
    resolved_fingerprints: list[str] = Field(default_factory=list)
    fix_regressions: list[dict[str, str]] = Field(default_factory=list)
    tests_executed: bool = False
    tests_passed: bool | None = None
    test_summary: str = ""


class AgentTaskRecord(BaseModel):
    task_id: str
    workflow_id: str
    agent_role: AgentRole
    priority: int = 5
    status: Literal["PENDING", "RUNNING", "SUCCEEDED", "FAILED", "CANCELLED", "SKIPPED"] = "PENDING"
    model_provider: str = ""
    model_name: str = ""
    attempts: int = 0
    duration_ms: int = 0
    tokens_in: int = 0
    tokens_out: int = 0
    estimated_cost_usd: float = 0.0
    error_detail: str = ""
    summary: dict[str, Any] = Field(default_factory=dict)
    started_at: str | None = None
    finished_at: str | None = None


class AgentEventLog(BaseModel):
    log_id: str
    workflow_id: str
    agent_role: AgentRole
    level: Literal["INFO", "WARNING", "ERROR"] = "INFO"
    message: str
    metadata: dict[str, Any] = Field(default_factory=dict)
    created_at: str = Field(default_factory=utc_now_iso)


class AutonomousWorkflowResult(BaseModel):
    workflow_id: str
    event_id: str = ""
    repo_id: str
    event_type: RepoEventType = RepoEventType.MANUAL_SCAN
    pr_number: int | None = None
    base_sha: str = ""
    head_sha: str = ""
    status: Literal["COMPLETED", "PARTIAL", "FAILED", "CANCELLED"] = "COMPLETED"
    review_run_id: str = ""
    impact: ChangeImpactReport = Field(default_factory=ChangeImpactReport)
    prioritized_findings: list[PrioritizedFinding] = Field(default_factory=list)
    regression: RegressionReport = Field(default_factory=RegressionReport)
    recommendations: list[Recommendation] = Field(default_factory=list)
    candidate_fix_ids: list[str] = Field(default_factory=list)
    tasks: list[AgentTaskRecord] = Field(default_factory=list)
    logs: list[AgentEventLog] = Field(default_factory=list)
    injection_signals_count: int = 0
    published_comment: bool = False
    comment_marker: str = ""
    duration_ms: int = 0
    tokens_in: int = 0
    tokens_out: int = 0
    estimated_cost_usd: float = 0.0
    retry_count: int = 0
    failed_tasks: int = 0
    started_at: str = Field(default_factory=utc_now_iso)
    finished_at: str = ""
    disclaimer: str = (
        "Autonomous scores and recommendations are heuristic aids; high-impact actions "
        "(merging PRs, pushing commits, modifying protected branches, applying fixes) "
        "always require explicit human authorization."
    )


class AutonomousMetrics(BaseModel):
    workflows_total: int = 0
    workflows_completed: int = 0
    workflows_partial: int = 0
    workflows_failed: int = 0
    tasks_succeeded: int = 0
    tasks_failed: int = 0
    avg_duration_ms: float = 0.0
    total_tokens_in: int = 0
    total_tokens_out: int = 0
    total_estimated_cost_usd: float = 0.0
    total_retries: int = 0
    new_regressions: int = 0
    open_recommendations: int = 0
    webhook_events_processed: int = 0
    feedback_valid: int = 0
    feedback_false_positive: int = 0
    precision_estimate_pct: float | None = None
