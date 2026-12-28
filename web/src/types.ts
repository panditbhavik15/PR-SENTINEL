export type Screen =
  | 'landing'
  | 'setup'
  | 'connections'
  | 'overview'
  | 'detail'
  | 'files'
  | 'findings'
  | 'autofix'
  | 'autonomous'
  | 'security'
  | 'agents'
  | 'fixes'
  | 'models'
  | 'selfhost';

export type ProvenanceLabel =
  | 'CONFIRMED_SCANNER_FINDING'
  | 'AI_SUGGESTED_FINDING'
  | 'REQUIRES_MANUAL_VERIFICATION';

export type FindingStatus = 'CONFIRMED' | 'LIKELY' | 'NEEDS_VALIDATION' | 'FALSE_POSITIVE';

export interface FileStatusEntry {
  file_path: string;
  old_path: string | null;
  change_type: string;
  classification: string;
  language: string;
  parse_mode: string;
  status: 'REVIEWED' | 'EXCLUDED' | 'FAILED' | 'PENDING';
  reason_code: string | null;
  reason_detail: string | null;
  lines_added: number;
  lines_deleted: number;
  llm_eligible: boolean;
  scanner_status: string;
}

export interface AgentOpinion {
  agent: string;
  severity: 'critical' | 'high' | 'medium' | 'low' | 'info';
  confidence_label: 'high' | 'medium' | 'low';
  confidence_score: number;
  note: string;
}

export interface ReviewFinding {
  finding_id: string;
  category: string;
  title: string;
  description: string;
  file_path: string;
  line_start: number;
  line_end: number;
  scope: string;
  evidence_snippet: string;
  why_it_matters: string;
  severity: 'critical' | 'high' | 'medium' | 'low' | 'info';
  confidence_label: 'high' | 'medium' | 'low';
  confidence_basis: string;
  suggested_remediation: string;
  provenance: ProvenanceLabel;
  verification_state: string;
  source_tools: string[];
  rule_id: string | null;
  cwe_id: string | null;
  merged_count: number;
  ai_enrichment: string | null;
  agent: string;
  agents: string[];
  agent_opinions: AgentOpinion[];
  status: FindingStatus;
  confidence_score: number;
  root_cause: string;
  impact: string;
  validation_method: string;
  related_tests: string[];
  consensus_note: string;
}

export interface ScannerExecutionRecord {
  tool_name: string;
  tool_version: string;
  ruleset_ref: string;
  status: string;
  duration_ms: number;
  findings_count: number;
  error_summary: string;
}

export interface CompletenessSummary {
  total_files: number;
  reviewed_files: number;
  excluded_files: number;
  failed_files: number;
  pending_files: number;
  reviewable_files: number;
  accounted_pct: number;
  processed_pct: number;
  reviewed_pct: number;
  excluded_by_reason: Record<string, number>;
  failed_by_reason: Record<string, number>;
}

export interface AgentTimelineEvent {
  timestamp: string;
  stage: string;
  detail: string;
  agent: string | null;
  batch_id: string | null;
  duration_ms: number | null;
}

export interface AgentExecutionRecord {
  agent: string;
  status: string;
  batches_total: number;
  batches_completed: number;
  findings_raw: number;
  findings_retained: number;
  tokens_in: number;
  tokens_out: number;
  latency_ms: number;
  started_at: string;
  finished_at: string | null;
  error: string;
  timeline: AgentTimelineEvent[];
}

export interface InvestigationEvidence {
  kind: string;
  file_path: string;
  line_start: number;
  line_end: number;
  excerpt: string;
  relation: string;
}

export interface RootCauseInvestigation {
  investigation_id: string;
  finding_id: string;
  status: string;
  title: string;
  root_cause: string;
  impact: string;
  conclusion: string;
  evidence: InvestigationEvidence[];
  trace_steps: string[];
  related_tests: string[];
  callers: string[];
  depth_used: number;
  tokens_used: number;
  token_budget: number;
  created_at: string;
}

export interface FixProposal {
  proposal_id: string;
  finding_id: string;
  file_path: string;
  status: string;
  explanation: string;
  unified_diff: string;
  base_sha256: string;
  test_command: string[];
  test_status: string;
  test_output: string;
  regression_check: string;
  dry_run: boolean;
  requires_approval: boolean;
  approved_by: string | null;
  approved_at: string | null;
  applied_at: string | null;
  validation_error: string;
  created_at: string;
}

export interface RegressionIssue {
  issue_id: string;
  kind: string;
  severity: 'critical' | 'high' | 'medium' | 'low' | 'info';
  file_path: string;
  line_start: number;
  line_end: number;
  title: string;
  description: string;
  evidence_snippet: string;
  related_tests: string[];
  fingerprint: string;
  status: FindingStatus;
  confidence_score: number;
  created_at: string;
}

export interface RegressionAnalysis {
  summary: string;
  risk_level: string;
  issues: RegressionIssue[];
  checks_run: Record<string, number>;
  related_tests: string[];
  created_at: string;
}

export interface ReviewMemoryEntry {
  memory_id: string;
  repo_key: string;
  kind: string;
  fingerprint: string;
  file_path: string | null;
  category: string | null;
  title: string;
  summary: string;
  payload: Record<string, unknown>;
  source_run_id: string | null;
  created_at: string;
  expires_at: string | null;
}

export interface ReviewResult {
  run_id: string;
  status: string;
  partial: boolean;
  change: {
    provider: string;
    repo: { display_name: string };
    title: string;
    base_ref: string;
    head_ref: string;
    head_sha: string;
  };
  model_provider: string;
  model_name: string;
  ingestion_mode: string;
  completeness: CompletenessSummary;
  file_statuses: FileStatusEntry[];
  findings: ReviewFinding[];
  rejected_findings: { rejection_id: string; raw_file_path: string; reason: string; detail: string }[];
  scanner_executions: ScannerExecutionRecord[];
  metrics: {
    wall_time_s: number;
    inference_time_s: number;
    tokens_in: number;
    tokens_out: number;
    tokens_estimated: boolean;
    batches_total: number;
    batches_succeeded: number;
    batches_failed: number;
    duplicates_merged: number;
    evidence_rejected: number;
    estimated_cost_usd: number;
  };
  risk_score: number;
  severity_distribution: Record<string, number>;
  agent_runs: AgentExecutionRecord[];
  investigations: RootCauseInvestigation[];
  fix_proposals: FixProposal[];
  regression_analysis: RegressionAnalysis | null;
  memory_applied: string[];
  warnings: string[];
  security_disclaimer: string;
  started_at: string;
  finished_at: string | null;
}

export interface RunSummary {
  run_id: string;
  provider: string;
  repo_ref: string;
  pr_number: number | null;
  head_sha: string;
  status: string;
  partial: number;
  model_provider: string;
  model_name: string;
  started_at: string;
  risk_score?: number;
}

export interface JobSnapshot {
  job_id: string;
  status: string;
  stage: string;
  percent: number;
  detail: string;
  run_id: string | null;
  error: string;
  created_at: string;
  updated_at: string;
}

export interface ReadyStatus {
  status: string;
  db_schema_version: number;
  model_health: { available: boolean; provider_id: string; model_name: string; detail: string };
  scanners: { tool_name: string; installed: boolean; version: string; license_note: string }[];
  git_providers: { name: string; status: string }[];
  intelligence?: Record<string, unknown>;
}

export interface SafeConfig {
  model_provider: string;
  model_name: string;
  ollama_base_url: string;
  openai_compat_configured: boolean;
  offline: boolean;
  model_is_external_egress: boolean;
  db_path: string;
  retention_days: number;
  allow_clone_fallback: boolean;
  github_token_set: boolean;
  gitlab_token_set: boolean;
  bitbucket_token_set: boolean;
  limits: Record<string, number>;
  policy: Record<string, unknown>;
  intelligence?: Record<string, unknown>;
}

export interface ValidationStepResult {
  step: string;
  status: 'PASSED' | 'FAILED' | 'SKIPPED' | 'UNAVAILABLE';
  duration_ms: number;
  command: string;
  summary: string;
  error_output: string;
}

export interface SideBySideFileDiff {
  file_path: string;
  language: string;
  original_code: string;
  updated_code: string;
  unified_diff: string;
  lines_added: number;
  lines_deleted: number;
}

export interface FixQualityScore {
  correctness: number;
  test_impact: number;
  security_impact: number;
  complexity_score: number;
  regression_risk: 'low' | 'medium' | 'high' | 'critical';
  confidence_score: number;
  uncalibrated_estimate: boolean;
  disclaimer: string;
  rationale: string[];
}

export interface AutoFixProposal {
  fix_id: string;
  run_id: string;
  finding_id: string;
  finding_title: string;
  category: string;
  severity: 'critical' | 'high' | 'medium' | 'low' | 'info';
  language: string;
  status: 'PENDING' | 'GENERATED' | 'VALIDATING' | 'VALIDATED' | 'VALIDATION_FAILED' | 'APPLIED' | 'REJECTED';
  root_cause: string;
  rationale: string;
  risk_level: 'low' | 'medium' | 'high' | 'critical';
  risk_reasons: string[];
  affected_files: string[];
  original_code: string;
  updated_code: string;
  unified_diff: string;
  side_by_side: SideBySideFileDiff[];
  validation_steps: ValidationStepResult[];
  baseline_comparison: {
    baseline_passed: boolean;
    patched_passed: boolean;
    new_failures: string[];
    resolved_issues: string[];
    pre_existing_failures: string[];
  } | null;
  quality: FixQualityScore | null;
  provider_id: string;
  model_name: string;
  tokens_in: number;
  tokens_out: number;
  estimated_cost_usd: number;
  generation_ms: number;
  validation_ms: number;
  attempt: number;
  cache_hit: boolean;
  error_detail: string;
  injection_signals_count: number;
  approval_required: boolean;
  created_at: string;
  updated_at: string;
}

export interface FixAuditEntry {
  audit_id: string;
  fix_id: string;
  run_id: string;
  action: string;
  actor: string;
  status: string;
  patch_sha256: string;
  detail: string;
  created_at: string;
}

export interface AutoFixMetrics {
  issues_detected: number;
  fixes_generated: number;
  fixes_validated: number;
  fixes_applied: number;
  fixes_rejected: number;
  failed_validations: number;
  success_rate_pct: number;
  avg_validation_ms: number;
  total_tokens_in: number;
  total_tokens_out: number;
  total_estimated_cost_usd: number;
  cache_hits: number;
}

export interface RepoIndexSnapshot {
  repo_id: string;
  total_files: number;
  indexed_files: number;
  skipped_unchanged: number;
  removed_files: number;
  languages: Record<string, number>;
  directories: string[];
  total_symbols: number;
  dependency_edges: number;
  endpoints: { file_path: string; method: string; path: string; handler: string; line: number }[];
  models: { file_path: string; name: string; kind: string; line: number; fields: string[] }[];
  test_files: string[];
  dependency_manifests: string[];
  conventions: Record<string, unknown>;
}

export interface SearchHit {
  file_path: string;
  language: string;
  score: number;
  matched_symbols: string[];
  snippet: string;
}

export interface PrioritizedFinding {
  finding: {
    finding_id: string;
    file_path: string;
    line_start: number;
    category: string;
    severity: string;
    title: string;
  };
  fingerprint: string;
  priority_score: number;
  priority_tier: 'P0' | 'P1' | 'P2' | 'P3';
  status: 'new' | 'persisting_debt';
  score_breakdown: Record<string, number>;
}

export interface AutonomousRecommendation {
  rec_id: string;
  workflow_id: string;
  repo_id: string;
  category: string;
  severity: 'critical' | 'high' | 'medium' | 'low' | 'info';
  priority_score: number;
  title: string;
  rationale: string;
  evidence: string;
  affected_files: string[];
  suggested_action: string;
  source_agent: string;
  created_at: string;
}

export interface AgentTaskRecord {
  task_id: string;
  agent_role: string;
  priority: number;
  status: string;
  model_provider: string;
  model_name: string;
  attempts: number;
  duration_ms: number;
  tokens_in: number;
  tokens_out: number;
  estimated_cost_usd: number;
  error_detail: string;
  summary: Record<string, unknown>;
}

export interface AgentEventLog {
  log_id: string;
  agent_role: string;
  level: string;
  message: string;
  created_at: string;
}

export interface AutonomousWorkflowResult {
  workflow_id: string;
  repo_id: string;
  event_type: string;
  status: string;
  pr_number: number | null;
  base_sha: string;
  head_sha: string;
  prioritized_findings: PrioritizedFinding[];
  regression: {
    previous_sha: string;
    current_sha: string;
    newly_introduced: PrioritizedFinding[];
    persisting_debt: PrioritizedFinding[];
    resolved_fingerprints: string[];
    fix_regressions: { fix_id: string; finding_id: string; new_failures: string }[];
    tests_executed: boolean;
    tests_passed: boolean | null;
    test_summary: string;
  };
  recommendations: AutonomousRecommendation[];
  candidate_fix_ids: string[];
  tasks: AgentTaskRecord[];
  logs: AgentEventLog[];
  injection_signals_count: number;
  duration_ms: number;
  tokens_in: number;
  tokens_out: number;
  estimated_cost_usd: number;
  retry_count: number;
  failed_tasks: number;
  started_at: string;
  disclaimer: string;
}

export interface AutonomousEventRow {
  event_id: string;
  provider: string;
  repo_id: string;
  event_type: string;
  pr_number: number | null;
  forced: number;
  status: string;
  received_at: string;
}

export interface AutonomousMetrics {
  workflows_total: number;
  workflows_completed: number;
  workflows_partial: number;
  workflows_failed: number;
  tasks_succeeded: number;
  tasks_failed: number;
  avg_duration_ms: number;
  total_tokens_in: number;
  total_tokens_out: number;
  total_estimated_cost_usd: number;
  total_retries: number;
  new_regressions: number;
  open_recommendations: number;
  webhook_events_processed: number;
  feedback_valid: number;
  feedback_false_positive: number;
  precision_estimate_pct: number | null;
}
