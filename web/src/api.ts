import type {
  AutoFixMetrics,
  AutoFixProposal,
  AutonomousEventRow,
  AutonomousMetrics,
  AutonomousRecommendation,
  AutonomousWorkflowResult,
  FixAuditEntry,
  FixProposal,
  JobSnapshot,
  ReadyStatus,
  ReviewMemoryEntry,
  RepoIndexSnapshot,
  ReviewResult,
  RunSummary,
  SafeConfig,
  SearchHit,
} from './types';

async function fetchJson<T>(url: string, init?: RequestInit): Promise<T> {
  const res = await fetch(url, {
    headers: { 'Content-Type': 'application/json', ...(init?.headers ?? {}) },
    ...init,
  });
  if (!res.ok) {
    let message = `HTTP ${res.status}`;
    try {
      const data = await res.json();
      message = data?.error?.message ?? data?.detail ?? message;
    } catch {
      /* ignore */
    }
    throw new Error(message);
  }
  return res.json();
}

export const api = {
  ready: () => fetchJson<ReadyStatus>('/api/v1/ready'),
  config: () => fetchJson<SafeConfig>('/api/v1/config'),
  listRuns: () => fetchJson<{ runs: RunSummary[] }>('/api/v1/runs'),
  getRun: (runId: string) => fetchJson<ReviewResult>(`/api/v1/runs/${encodeURIComponent(runId)}`),
  triggerRun: (body: {
    patch_path?: string;
    local_repo_path?: string;
    base_ref?: string;
    head_ref?: string;
    model_provider?: string;
    scanners_only?: boolean;
  }) => fetchJson<ReviewResult>('/api/v1/runs', { method: 'POST', body: JSON.stringify(body) }),
  createJob: (body: {
    patch_path?: string;
    local_repo_path?: string;
    base_ref?: string;
    head_ref?: string;
    model_provider?: string;
    scanners_only?: boolean;
  }) => fetchJson<JobSnapshot>('/api/v1/jobs', { method: 'POST', body: JSON.stringify(body) }),
  getJob: (jobId: string) => fetchJson<JobSnapshot>(`/api/v1/jobs/${encodeURIComponent(jobId)}`),
  cancelJob: (jobId: string) =>
    fetchJson<JobSnapshot>(`/api/v1/jobs/${encodeURIComponent(jobId)}/cancel`, { method: 'POST' }),
  sendFeedback: (runId: string, findingId: string, verdict: string, note = '') =>
    fetchJson(`/api/v1/findings/${encodeURIComponent(findingId)}/feedback?run_id=${encodeURIComponent(runId)}`, {
      method: 'POST',
      body: JSON.stringify({ verdict, note }),
    }),
  applyFix: (runId: string, proposalId: string, workspacePath: string, approvedBy = 'human') =>
    fetchJson<{ proposal: FixProposal }>(
      `/api/v1/runs/${encodeURIComponent(runId)}/fixes/${encodeURIComponent(proposalId)}/apply`,
      {
        method: 'POST',
        body: JSON.stringify({ approved: true, approved_by: approvedBy, workspace_path: workspacePath }),
      }
    ),
  listMemory: (repoKey: string, kind = '') =>
    fetchJson<{ repo_key: string; count: number; entries: ReviewMemoryEntry[] }>(
      `/api/v1/memory?repo_key=${encodeURIComponent(repoKey)}&kind=${encodeURIComponent(kind)}`
    ),
  deleteMemory: (repoKey: string, memoryId = '') =>
    fetchJson<{ deleted: number }>(
      `/api/v1/memory?repo_key=${encodeURIComponent(repoKey)}&memory_id=${encodeURIComponent(memoryId)}`,
      { method: 'DELETE' }
    ),
  saveConvention: (repoKey: string, conventions: string) =>
    fetchJson<{ memory_id: string }>('/api/v1/memory/conventions', {
      method: 'POST',
      body: JSON.stringify({ repo_key: repoKey, conventions }),
    }),
  exportUrl: (runId: string, format: 'markdown' | 'json' | 'sarif' | 'codeclimate') =>
    `/api/v1/runs/${encodeURIComponent(runId)}/export?format=${format}`,
  fixMetrics: (runId = '') =>
    fetchJson<AutoFixMetrics>(`/api/v1/fixes/metrics${runId ? `?run_id=${encodeURIComponent(runId)}` : ''}`),
  listFixes: (filters: { run_id?: string; severity?: string; language?: string; status?: string; risk_level?: string }) => {
    const q = new URLSearchParams();
    Object.entries(filters).forEach(([k, v]) => {
      if (v && v !== 'ALL') q.set(k, v);
    });
    const qs = q.toString();
    return fetchJson<{ count: number; fixes: AutoFixProposal[] }>(`/api/v1/fixes${qs ? `?${qs}` : ''}`);
  },
  previewFix: (fixId: string) =>
    fetchJson<{ proposal: AutoFixProposal; audit: FixAuditEntry[] }>(`/api/v1/fixes/${encodeURIComponent(fixId)}/preview`),
  generateFixes: (body: {
    run_id: string;
    finding_id?: string;
    workspace_path: string;
    model_provider?: string;
    feedback?: string;
  }) => fetchJson<{ fixes: AutoFixProposal[]; errors: { finding_id: string; error: string }[] }>('/api/v1/fixes/generate', {
    method: 'POST',
    body: JSON.stringify(body),
  }),
  validateFix: (fixId: string, workspace_path: string) =>
    fetchJson<AutoFixProposal>(`/api/v1/fixes/${encodeURIComponent(fixId)}/validate`, {
      method: 'POST',
      body: JSON.stringify({ workspace_path }),
    }),
  applyAutofix: (fixId: string, workspace_path: string, approved: boolean) =>
    fetchJson<AutoFixProposal>(`/api/v1/fixes/${encodeURIComponent(fixId)}/apply`, {
      method: 'POST',
      body: JSON.stringify({ workspace_path, approved }),
    }),
  rejectFix: (fixId: string, reason = '') =>
    fetchJson<AutoFixProposal>(`/api/v1/fixes/${encodeURIComponent(fixId)}/reject`, {
      method: 'POST',
      body: JSON.stringify({ reason }),
    }),
  regenerateFix: (fixId: string, workspace_path: string, feedback = '', model_provider?: string) =>
    fetchJson<AutoFixProposal>(`/api/v1/fixes/${encodeURIComponent(fixId)}/regenerate`, {
      method: 'POST',
      body: JSON.stringify({ workspace_path, feedback, model_provider }),
    }),
  autonomousMetrics: (repoId = '') =>
    fetchJson<AutonomousMetrics>(`/api/v1/autonomous/metrics${repoId ? `?repo_id=${encodeURIComponent(repoId)}` : ''}`),
  autonomousWorkflows: (repoId = '') =>
    fetchJson<{ count: number; workflows: AutonomousWorkflowResult[] }>(
      `/api/v1/autonomous/workflows${repoId ? `?repo_id=${encodeURIComponent(repoId)}` : ''}`
    ),
  autonomousRecommendations: (repoId = '') =>
    fetchJson<{ count: number; recommendations: AutonomousRecommendation[] }>(
      `/api/v1/autonomous/recommendations${repoId ? `?repo_id=${encodeURIComponent(repoId)}` : ''}`
    ),
  autonomousEvents: (repoId = '') =>
    fetchJson<{ count: number; events: AutonomousEventRow[] }>(
      `/api/v1/autonomous/events${repoId ? `?repo_id=${encodeURIComponent(repoId)}` : ''}`
    ),
  indexRepository: (repo_id: string, workspace_path: string) =>
    fetchJson<RepoIndexSnapshot>('/api/v1/autonomous/index', {
      method: 'POST',
      body: JSON.stringify({ repo_id, workspace_path }),
    }),
  searchRepository: (repoId: string, q: string) =>
    fetchJson<{ repo_id: string; query: string; hits: SearchHit[] }>(
      `/api/v1/autonomous/index/${encodeURIComponent(repoId)}/search?q=${encodeURIComponent(q)}`
    ),
  runAutonomousWorkflow: (body: {
    repo_id: string;
    local_repo_path: string;
    base_ref?: string;
    head_ref?: string;
    model_provider?: string;
    generate_fixes?: boolean;
  }) =>
    fetchJson<AutonomousWorkflowResult>('/api/v1/autonomous/workflows/run', {
      method: 'POST',
      body: JSON.stringify(body),
    }),
};
