import type { ReadyStatus, ReviewResult, RunSummary, SafeConfig } from './types';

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
  sendFeedback: (runId: string, findingId: string, verdict: string, note = '') =>
    fetchJson(`/api/v1/findings/${encodeURIComponent(findingId)}/feedback?run_id=${encodeURIComponent(runId)}`, {
      method: 'POST',
      body: JSON.stringify({ verdict, note }),
    }),
  exportUrl: (runId: string, format: 'markdown' | 'json' | 'sarif' | 'codeclimate') =>
    `/api/v1/runs/${encodeURIComponent(runId)}/export?format=${format}`,
};
