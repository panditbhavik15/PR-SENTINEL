import { useEffect, useState } from 'react';
import { Bot, Database, Play, Search } from 'lucide-react';
import { api } from './api';
import type {
  AutonomousEventRow,
  AutonomousMetrics,
  AutonomousRecommendation,
  AutonomousWorkflowResult,
  RepoIndexSnapshot,
  SearchHit,
} from './types';

const TIER_STYLE: Record<string, string> = {
  P0: 'border-rose-500/50 bg-rose-500/15 text-rose-200',
  P1: 'border-orange-500/50 bg-orange-500/15 text-orange-200',
  P2: 'border-amber-500/40 bg-amber-500/10 text-amber-200',
  P3: 'border-sky-500/40 bg-sky-500/10 text-sky-200',
};

const TASK_STYLE: Record<string, string> = {
  SUCCEEDED: 'border-emerald-500/40 bg-emerald-500/10 text-emerald-200',
  FAILED: 'border-rose-500/50 bg-rose-500/15 text-rose-200',
  RUNNING: 'border-cyan-500/40 bg-cyan-500/10 text-cyan-200',
  CANCELLED: 'border-slate-600 bg-slate-800 text-slate-300',
};

interface Props {
  workspacePath: string;
  modelProvider: 'mock' | 'ollama';
  onNotice: (msg: string) => void;
  onError: (msg: string) => void;
}

export function AutonomousPanel({ workspacePath, modelProvider, onNotice, onError }: Props) {
  const [repoId, setRepoId] = useState('local/repo');
  const [wsPath, setWsPath] = useState(workspacePath || '.');
  const [searchQuery, setSearchQuery] = useState('');
  const [tab, setTab] = useState<'workflows' | 'recs' | 'regressions' | 'events'>('workflows');
  const [busy, setBusy] = useState(false);

  const [metrics, setMetrics] = useState<AutonomousMetrics | null>(null);
  const [workflows, setWorkflows] = useState<AutonomousWorkflowResult[]>([]);
  const [selectedWf, setSelectedWf] = useState<AutonomousWorkflowResult | null>(null);
  const [recs, setRecs] = useState<AutonomousRecommendation[]>([]);
  const [events, setEvents] = useState<AutonomousEventRow[]>([]);
  const [indexSnap, setIndexSnap] = useState<RepoIndexSnapshot | null>(null);
  const [hits, setHits] = useState<SearchHit[]>([]);

  async function refresh() {
    try {
      const [m, w, r, e] = await Promise.all([
        api.autonomousMetrics(),
        api.autonomousWorkflows(),
        api.autonomousRecommendations(),
        api.autonomousEvents(),
      ]);
      setMetrics(m);
      setWorkflows(w.workflows);
      setRecs(r.recommendations);
      setEvents(e.events);
      if (!selectedWf && w.workflows.length > 0) {
        setSelectedWf(w.workflows[0]);
      }
    } catch (err) {
      onError(err instanceof Error ? err.message : 'Failed to load autonomous intelligence data');
    }
  }

  useEffect(() => {
    void refresh();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  async function handleIndex() {
    setBusy(true);
    try {
      const snap = await api.indexRepository(repoId.trim() || 'local/repo', wsPath.trim() || '.');
      setIndexSnap(snap);
      onNotice(
        `Indexed ${snap.repo_id}: ${snap.total_files} files (${snap.indexed_files} updated, ${snap.skipped_unchanged} unchanged), ${snap.total_symbols} symbols.`
      );
    } catch (err) {
      onError(err instanceof Error ? err.message : 'Repository indexing failed');
    } finally {
      setBusy(false);
    }
  }

  async function handleSearch() {
    if (!searchQuery.trim()) return;
    setBusy(true);
    try {
      const res = await api.searchRepository(repoId.trim() || 'local/repo', searchQuery.trim());
      setHits(res.hits);
      onNotice(`Found ${res.hits.length} match(es) for "${searchQuery.trim()}".`);
    } catch (err) {
      onError(err instanceof Error ? err.message : 'Code search failed');
    } finally {
      setBusy(false);
    }
  }

  async function handleRunWorkflow() {
    setBusy(true);
    try {
      const wf = await api.runAutonomousWorkflow({
        repo_id: repoId.trim() || 'local/repo',
        local_repo_path: wsPath.trim() || '.',
        model_provider: modelProvider,
        generate_fixes: true,
      });
      setSelectedWf(wf);
      onNotice(
        `Workflow ${wf.workflow_id} ${wf.status}: ${wf.prioritized_findings.length} prioritized finding(s), ${wf.recommendations.length} recommendation(s).`
      );
      await refresh();
    } catch (err) {
      onError(err instanceof Error ? err.message : 'Autonomous workflow failed');
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="space-y-4">
      <div className="grid gap-3 sm:grid-cols-4 lg:grid-cols-7">
        {[
          ['Workflows', metrics?.workflows_total ?? 0],
          ['Tasks OK / Fail', `${metrics?.tasks_succeeded ?? 0} / ${metrics?.tasks_failed ?? 0}`],
          ['Avg Duration', `${metrics?.avg_duration_ms ?? 0} ms`],
          ['New Regressions', metrics?.new_regressions ?? 0],
          ['Recommendations', metrics?.open_recommendations ?? 0],
          ['Webhook Events', metrics?.webhook_events_processed ?? 0],
          [
            'Est. Precision',
            metrics?.precision_estimate_pct !== null && metrics?.precision_estimate_pct !== undefined
              ? `${metrics.precision_estimate_pct}%`
              : '—',
          ],
        ].map(([label, val]) => (
          <div key={String(label)} className="rounded-lg border border-slate-800 bg-slate-900/70 p-3">
            <div className="text-[11px] uppercase tracking-wide text-slate-400">{label}</div>
            <div className="mt-1 font-mono text-lg font-semibold text-white">{val}</div>
          </div>
        ))}
      </div>

      <section className="rounded-lg border border-slate-800 bg-slate-900/70 p-4">
        <div className="flex flex-wrap items-end gap-2">
          <label className="text-xs text-slate-300">
            Repo ID
            <input
              value={repoId}
              onChange={(e) => setRepoId(e.target.value)}
              className="mt-1 block w-44 rounded border border-slate-700 bg-slate-950 px-2 py-1.5 font-mono text-xs text-white"
            />
          </label>
          <label className="text-xs text-slate-300">
            Workspace Path
            <input
              value={wsPath}
              onChange={(e) => setWsPath(e.target.value)}
              className="mt-1 block w-64 rounded border border-slate-700 bg-slate-950 px-2 py-1.5 font-mono text-xs text-white"
            />
          </label>
          <button
            type="button"
            disabled={busy}
            onClick={() => void handleIndex()}
            className="inline-flex items-center gap-1.5 rounded border border-cyan-500/40 bg-cyan-500/10 px-3 py-1.5 text-xs font-medium text-cyan-200 hover:bg-cyan-500/20 disabled:opacity-50"
          >
            <Database className="h-3.5 w-3.5" /> Index Repo
          </button>
          <button
            type="button"
            disabled={busy}
            onClick={() => void handleRunWorkflow()}
            className="inline-flex items-center gap-1.5 rounded bg-cyan-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-cyan-500 disabled:opacity-50"
          >
            <Play className="h-3.5 w-3.5" /> Run Multi-Agent Scan
          </button>
        </div>

        <div className="mt-3 flex flex-wrap items-center gap-2">
          <input
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.target.value)}
            placeholder="Semantic code search (e.g., webhook signature hmac, sqlite lock)…"
            className="min-w-[260px] flex-1 rounded border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-white"
          />
          <button
            type="button"
            disabled={busy}
            onClick={() => void handleSearch()}
            className="inline-flex items-center gap-1 rounded border border-slate-700 px-3 py-1.5 text-xs text-slate-200 hover:border-cyan-400"
          >
            <Search className="h-3.5 w-3.5" /> Search Index
          </button>
        </div>

        {indexSnap && (
          <p className="mt-2 font-mono text-[11px] text-cyan-300">
            Index snapshot: {indexSnap.total_files} files · {indexSnap.total_symbols} symbols · {indexSnap.dependency_edges} edges · {indexSnap.endpoints.length} endpoints · {indexSnap.models.length} models · {indexSnap.test_files.length} test files.
          </p>
        )}

        {hits.length > 0 && (
          <div className="mt-3 space-y-1.5">
            {hits.map((h) => (
              <div key={h.file_path} className="rounded border border-slate-800 bg-slate-950 p-2 text-xs">
                <div className="flex items-center justify-between">
                  <span className="font-mono text-cyan-300">{h.file_path}</span>
                  <span className="font-mono text-[11px] text-slate-400">score {h.score} · {h.language}</span>
                </div>
                {h.matched_symbols.length > 0 && (
                  <div className="mt-0.5 text-[11px] text-emerald-300">symbols: {h.matched_symbols.join(', ')}</div>
                )}
              </div>
            ))}
          </div>
        )}

        {metrics && (
          <p className="mt-2 font-mono text-[11px] text-slate-400">
            Tokens: {metrics.total_tokens_in} in / {metrics.total_tokens_out} out · Est. cost: ${metrics.total_estimated_cost_usd.toFixed(4)} · Retries: {metrics.total_retries} · Feedback: {metrics.feedback_valid} valid / {metrics.feedback_false_positive} FP.
          </p>
        )}
      </section>

      <div className="flex flex-wrap gap-1">
        {(
          [
            ['workflows', `Workflows & Agent Tasks (${workflows.length})`],
            ['recs', `Recommendations (${recs.length})`],
            ['regressions', 'Regressions vs Debt'],
            ['events', `Webhook & Events (${events.length})`],
          ] as const
        ).map(([id, label]) => (
          <button
            key={id}
            type="button"
            onClick={() => setTab(id)}
            className={`rounded px-3 py-1.5 text-xs font-medium ${
              tab === id ? 'bg-cyan-600 text-white' : 'bg-slate-900 text-slate-300 hover:bg-slate-800'
            }`}
          >
            {label}
          </button>
        ))}
      </div>

      {tab === 'workflows' && (
        <div className="grid gap-4 lg:grid-cols-3">
          <div className="space-y-2">
            {workflows.length === 0 ? (
              <div className="rounded border border-slate-800 bg-slate-900/60 p-4 text-xs text-slate-400">
                No autonomous workflows run yet.
              </div>
            ) : (
              workflows.map((wf) => (
                <button
                  key={wf.workflow_id}
                  type="button"
                  onClick={() => setSelectedWf(wf)}
                  className={`w-full rounded border p-3 text-left text-xs ${
                    selectedWf?.workflow_id === wf.workflow_id
                      ? 'border-cyan-500/60 bg-cyan-950/30'
                      : 'border-slate-800 bg-slate-900/60 hover:bg-slate-800/60'
                  }`}
                >
                  <div className="flex items-center justify-between">
                    <span className="font-mono text-cyan-300">{wf.workflow_id}</span>
                    <span className="font-mono text-[10px] text-slate-300">{wf.status}</span>
                  </div>
                  <div className="mt-1 text-slate-300">{wf.repo_id} · {wf.event_type}</div>
                  <div className="mt-0.5 font-mono text-[11px] text-slate-400">
                    {wf.duration_ms} ms · {wf.prioritized_findings.length} findings · {wf.recommendations.length} recs
                  </div>
                </button>
              ))
            )}
          </div>
          <div className="space-y-3 lg:col-span-2">
            {selectedWf ? (
              <div className="rounded-lg border border-slate-800 bg-slate-900/70 p-4 text-xs">
                <div className="flex items-center gap-2">
                  <Bot className="h-4 w-4 text-cyan-400" />
                  <span className="font-semibold text-white">Agent Execution Breakdown — {selectedWf.workflow_id}</span>
                </div>
                <table className="mt-3 w-full text-left">
                  <thead className="border-b border-slate-800 text-slate-400">
                    <tr>
                      <th className="py-1.5">Agent</th>
                      <th>Status</th>
                      <th>Model</th>
                      <th>Tries</th>
                      <th>Time</th>
                      <th>Tokens</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-800">
                    {selectedWf.tasks.map((t) => (
                      <tr key={t.task_id}>
                        <td className="py-1.5 font-mono text-white">{t.agent_role}</td>
                        <td>
                          <span className={`rounded border px-1.5 py-0.5 font-mono text-[10px] ${TASK_STYLE[t.status] ?? ''}`}>
                            {t.status}
                          </span>
                        </td>
                        <td className="font-mono text-slate-300">{t.model_provider}/{t.model_name}</td>
                        <td className="font-mono">{t.attempts}</td>
                        <td className="font-mono">{t.duration_ms} ms</td>
                        <td className="font-mono">{t.tokens_in}/{t.tokens_out}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
                <div className="mt-3">
                  <div className="mb-1 text-[11px] font-semibold uppercase text-slate-400">Agent Logs</div>
                  <ul className="max-h-40 space-y-0.5 overflow-auto rounded border border-slate-800 bg-slate-950 p-2 font-mono text-[11px] text-slate-300">
                    {selectedWf.logs.map((lg) => (
                      <li key={lg.log_id}>[{lg.level}] {lg.agent_role}: {lg.message}</li>
                    ))}
                  </ul>
                </div>
                <p className="mt-2 text-[11px] text-amber-200/90">{selectedWf.disclaimer}</p>
              </div>
            ) : (
              <div className="rounded border border-slate-800 bg-slate-900/50 p-6 text-xs text-slate-400">
                Select a workflow to inspect agent tasks and logs.
              </div>
            )}
          </div>
        </div>
      )}

      {tab === 'recs' && (
        <div className="space-y-2">
          {recs.length === 0 ? (
            <div className="rounded border border-slate-800 bg-slate-900/50 p-6 text-center text-xs text-slate-400">
              No recommendations generated yet.
            </div>
          ) : (
            recs.map((rec) => (
              <div key={rec.rec_id} className="rounded-lg border border-slate-800 bg-slate-900/70 p-3 text-xs">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="rounded border border-cyan-500/40 bg-cyan-500/10 px-1.5 py-0.5 font-mono text-[10px] text-cyan-200">
                    {rec.category}
                  </span>
                  <span className="rounded border border-slate-700 bg-slate-800 px-1.5 py-0.5 font-mono text-[10px] uppercase text-slate-200">
                    {rec.severity} · {rec.priority_score}
                  </span>
                  <span className="font-mono text-[10px] text-slate-400">{rec.source_agent}</span>
                </div>
                <h3 className="mt-1 text-sm font-semibold text-white">{rec.title}</h3>
                <p className="mt-0.5 text-slate-300">{rec.rationale}</p>
                <p className="mt-1 font-mono text-[11px] text-slate-400">Evidence: {rec.evidence}</p>
                <p className="mt-1 text-emerald-300">Action: {rec.suggested_action}</p>
              </div>
            ))
          )}
        </div>
      )}

      {tab === 'regressions' && (
        <div className="space-y-3">
          {!selectedWf ? (
            <div className="rounded border border-slate-800 bg-slate-900/50 p-6 text-xs text-slate-400">
              Select a workflow first to compare newly introduced risks vs persisting debt.
            </div>
          ) : (
            <>
              <div className="grid gap-3 md:grid-cols-2">
                <div className="rounded-lg border border-rose-500/30 bg-slate-900/70 p-4 text-xs">
                  <h3 className="mb-2 font-semibold text-rose-200">
                    Newly Introduced ({selectedWf.regression.newly_introduced.length})
                  </h3>
                  {selectedWf.regression.newly_introduced.length === 0 ? (
                    <p className="text-slate-400">None in this run.</p>
                  ) : (
                    selectedWf.regression.newly_introduced.map((pf) => (
                      <div key={pf.fingerprint} className="mb-2 rounded border border-slate-800 bg-slate-950 p-2">
                        <span className={`rounded border px-1.5 py-0.5 font-mono text-[10px] ${TIER_STYLE[pf.priority_tier]}`}>
                          {pf.priority_tier} · {pf.priority_score}
                        </span>
                        <span className="ml-2 font-semibold text-white">{pf.finding.title}</span>
                        <div className="mt-0.5 font-mono text-[11px] text-slate-400">{pf.finding.file_path}:{pf.finding.line_start}</div>
                      </div>
                    ))
                  )}
                </div>
                <div className="rounded-lg border border-slate-800 bg-slate-900/70 p-4 text-xs">
                  <h3 className="mb-2 font-semibold text-slate-200">
                    Persisting Technical Debt ({selectedWf.regression.persisting_debt.length}) · Resolved ({selectedWf.regression.resolved_fingerprints.length})
                  </h3>
                  {selectedWf.regression.persisting_debt.length === 0 ? (
                    <p className="text-slate-400">No persisting debt carried over.</p>
                  ) : (
                    selectedWf.regression.persisting_debt.map((pf) => (
                      <div key={pf.fingerprint} className="mb-2 rounded border border-slate-800 bg-slate-950 p-2">
                        <span className={`rounded border px-1.5 py-0.5 font-mono text-[10px] ${TIER_STYLE[pf.priority_tier]}`}>
                          {pf.priority_tier} · {pf.priority_score}
                        </span>
                        <span className="ml-2 text-slate-200">{pf.finding.title}</span>
                      </div>
                    ))
                  )}
                </div>
              </div>
              {selectedWf.regression.fix_regressions.length > 0 && (
                <div className="rounded border border-amber-500/40 bg-amber-950/30 p-3 text-xs text-amber-200">
                  <strong>Fix Regressions Detected:</strong>{' '}
                  {selectedWf.regression.fix_regressions.map((fr) => `${fr.fix_id} (${fr.new_failures})`).join(', ')}
                </div>
              )}
            </>
          )}
        </div>
      )}

      {tab === 'events' && (
        <div className="overflow-x-auto rounded-lg border border-slate-800 bg-slate-900/70 p-3 text-xs">
          <table className="w-full text-left">
            <thead className="border-b border-slate-800 text-slate-400">
              <tr>
                <th className="py-2">Event ID</th>
                <th>Provider</th>
                <th>Repo</th>
                <th>Type</th>
                <th>PR</th>
                <th>Force Push</th>
                <th>Status</th>
                <th>Received</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-800">
              {events.map((ev) => (
                <tr key={ev.event_id}>
                  <td className="py-2 font-mono text-cyan-300">{ev.event_id}</td>
                  <td>{ev.provider}</td>
                  <td className="font-mono">{ev.repo_id}</td>
                  <td className="font-mono">{ev.event_type}</td>
                  <td>{ev.pr_number ?? '—'}</td>
                  <td>{ev.forced ? 'YES' : 'no'}</td>
                  <td className="font-mono text-emerald-300">{ev.status}</td>
                  <td className="text-slate-400">{ev.received_at.slice(0, 19)}Z</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
