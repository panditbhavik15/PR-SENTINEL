export type Screen =
  | 'landing'
  | 'setup'
  | 'connections'
  | 'overview'
  | 'detail'
  | 'files'
  | 'findings'
  | 'security'
  | 'models'
  | 'selfhost';

export type ProvenanceLabel =
  | 'CONFIRMED_SCANNER_FINDING'
  | 'AI_SUGGESTED_FINDING'
  | 'REQUIRES_MANUAL_VERIFICATION';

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
  };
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
}

export interface ReadyStatus {
  status: string;
  db_schema_version: number;
  model_health: { available: boolean; provider_id: string; model_name: string; detail: string };
  scanners: { tool_name: string; installed: boolean; version: string; license_note: string }[];
  git_providers: { name: string; status: string }[];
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
}
