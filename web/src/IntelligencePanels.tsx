import { useEffect, useMemo, useState } from 'react';
import { api } from './api';
import type { FixProposal, ReviewMemoryEntry, ReviewResult } from './types';

const STATUS_STYLE: Record<string, string> = {
  CONFIRMED: 'border-emerald-500/50 bg-emerald-500/15 text-emerald-200',
  LIKELY: 'border-cyan-500/50 bg-cyan-500/15 text-cyan-200',
  NEEDS_VALIDATION: 'border-amber-500/50 bg-amber-500/15 text-amber-200',
  FALSE_POSITIVE: 'border-slate-600 bg-slate-800 text-slate-300',
  SUCCEEDED: 'border-emerald-500/40 bg-emerald-500/10 text-emerald-300',
  FAILED: 'border-rose-500/50 bg-rose-500/15 text-rose-300',
  TESTS_PASSED: 'border-emerald-500/40 bg-emerald-500/10 text-emerald-300',
  TESTS_FAILED: 'border-rose-500/50 bg-rose-500/15 text-rose-300',
  REJECTED: 'border-rose-500/50 bg-rose-500/15 text-rose-300',
  APPLIED: 'border-cyan-500/50 bg-cyan-500/15 text-cyan-200',
  VALIDATED: 'border-amber-500/50 bg-amber-500/15 text-amber-200',
  SKIPPED: 'border-slate-600 bg-slate-800 text-slate-300',
};

function Card({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <section className="rounded-lg border border-slate-800 bg-slate-900/70 p-4">
      <h2 className="mb-3 text-sm font-semibold uppercase tracking-wide text-slate-200">{title}</h2>
      {children}
    </section>
  );
}

function Badge({ label }: { label: string }) {
  return (
    <span className={`rounded border px-1.5 py-0.5 font-mono text-[10px] ${STATUS_STYLE[label] ?? 'border-slate-700 bg-slate-800 text-slate-300'}`}>
      {label}
    </span>
  );
}

export function AgentsPanel({ run }: { run: ReviewResult | null }) {
  const repoKey = run ? `${run.change.provider}:${run.change.repo.display_name}` : '';
  const [entries, setEntries] = useState<ReviewMemoryEntry[]>([]);
  const [memoryError, setMemoryError] = useState<string | null>(null);
  const [conventions, setConventions] = useState('');
  const [memoryRefresh, setMemoryRefresh] = useState(0);

  useEffect(() => {
    if (!repoKey) {
      setEntries([]);
      return;
    }
    let cancelled = false;
    api
      .listMemory(repoKey)
      .then((res) => {
        if (!cancelled) {
          setEntries(res.entries);
          setMemoryError(null);
        }
      })
      .catch((err) => {
        if (!cancelled) setMemoryError(err instanceof Error ? err.message : 'Failed to load memory');
      });
    return () => {
      cancelled = true;
    };
  }, [repoKey, memoryRefresh]);

  const timeline = useMemo(() => {
    if (!run) return [];
    return run.agent_runs
      .flatMap((agent) =>
        agent.timeline.map((event) => ({ ...event, agent: event.agent ?? agent.agent }))
      )
      .sort((a, b) => a.timestamp.localeCompare(b.timestamp));
  }, [run]);

  async function saveConvention() {
    if (!repoKey || !conventions.trim()) return;
    try {
      await api.saveConvention(repoKey, conventions.trim());
      setConventions('');
      setMemoryRefresh((n) => n + 1);
    } catch (err) {
      setMemoryError(err instanceof Error ? err.message : 'Failed to save convention');
    }
  }

  async function deleteEntry(memoryId: string) {
    if (!repoKey) return;
    try {
      await api.deleteMemory(repoKey, memoryId);
      setMemoryRefresh((n) => n + 1);
    } catch (err) {
      setMemoryError(err instanceof Error ? err.message : 'Failed to delete memory');
    }
  }

  if (!run) {
    return <Card title="Agent Intelligence">No active run selected. Trigger or select a review first.</Card>;
  }

  return (
    <div className="space-y-4">
      <Card title="Review Risk, Tokens & Model Cost">
        <div className="grid grid-cols-2 gap-2 text-xs sm:grid-cols-5">
          <div className="rounded border border-slate-800 bg-slate-950 p-3">
            <div className="text-[11px] uppercase text-slate-400">Risk Score</div>
            <div className="mt-1 font-mono text-xl font-bold text-white">{run.risk_score.toFixed(1)} / 100</div>
          </div>
          <div className="rounded border border-slate-800 bg-slate-950 p-3">
            <div className="text-[11px] uppercase text-slate-400">Tokens In</div>
            <div className="mt-1 font-mono text-xl font-bold text-cyan-200">{run.metrics.tokens_in}</div>
          </div>
          <div className="rounded border border-slate-800 bg-slate-950 p-3">
            <div className="text-[11px] uppercase text-slate-400">Tokens Out</div>
            <div className="mt-1 font-mono text-xl font-bold text-cyan-200">{run.metrics.tokens_out}</div>
          </div>
          <div className="rounded border border-slate-800 bg-slate-950 p-3">
            <div className="text-[11px] uppercase text-slate-400">Estimated Cost</div>
            <div className="mt-1 font-mono text-xl font-bold text-emerald-200">${run.metrics.estimated_cost_usd.toFixed(4)}</div>
          </div>
          <div className="rounded border border-slate-800 bg-slate-950 p-3">
            <div className="text-[11px] uppercase text-slate-400">Memory Applied</div>
            <div className="mt-1 font-mono text-xl font-bold text-white">{run.memory_applied.length}</div>
          </div>
        </div>
        {run.metrics.tokens_estimated && (
          <p className="mt-2 text-[11px] text-slate-400">Token counts are local estimates. Costs use configured per-1K rates.</p>
        )}
      </Card>

      <Card title="Agent Analysis Results">
        {run.agent_runs.length === 0 ? (
          <p className="text-xs text-slate-400">No agents ran for this review.</p>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead className="border-b border-slate-800 text-slate-400">
                <tr>
                  <th className="py-2">Agent</th>
                  <th>Status</th>
                  <th>Batches</th>
                  <th>Raw / Retained</th>
                  <th>Tokens</th>
                  <th>Latency</th>
                  <th>Error</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-800">
                {run.agent_runs.map((agent) => (
                  <tr key={agent.agent}>
                    <td className="py-2 font-mono text-white">{agent.agent}</td>
                    <td><Badge label={agent.status} /></td>
                    <td className="font-mono">{agent.batches_completed}/{agent.batches_total}</td>
                    <td className="font-mono">{agent.findings_raw} / {agent.findings_retained}</td>
                    <td className="font-mono text-slate-300">{agent.tokens_in + agent.tokens_out}</td>
                    <td className="font-mono text-slate-300">{agent.latency_ms} ms</td>
                    <td className="text-rose-300">{agent.error || '—'}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>

      <Card title="Agent Execution Timeline">
        {timeline.length === 0 ? (
          <p className="text-xs text-slate-400">No timeline events recorded.</p>
        ) : (
          <ol className="space-y-1 text-xs">
            {timeline.map((event, index) => (
              <li key={`${event.timestamp}-${index}`} className="flex flex-wrap gap-2 rounded border border-slate-800 bg-slate-950 px-2 py-1.5">
                <span className="font-mono text-[10px] text-slate-500">{event.timestamp.slice(11, 23)}</span>
                <span className="font-mono text-cyan-300">{event.agent}</span>
                <span className="font-mono text-amber-200">{event.stage}</span>
                <span className="text-slate-300">{event.detail}</span>
                {event.duration_ms !== null && <span className="ml-auto font-mono text-slate-500">{event.duration_ms} ms</span>}
              </li>
            ))}
          </ol>
        )}
      </Card>

      <Card title="Root Cause Investigations & Evidence Viewer">
        {run.investigations.length === 0 ? (
          <p className="text-xs text-slate-400">No investigations recorded.</p>
        ) : (
          <div className="space-y-3">
            {run.investigations.map((inv) => (
              <article key={inv.investigation_id} className="rounded border border-slate-800 bg-slate-950 p-3 text-xs">
                <div className="flex flex-wrap items-center gap-2">
                  <Badge label={inv.status} />
                  <span className="font-semibold text-white">{inv.title}</span>
                  <span className="font-mono text-slate-500">{inv.finding_id} · depth {inv.depth_used} · {inv.tokens_used}/{inv.token_budget} tokens</span>
                </div>
                <p className="mt-2 text-slate-300"><strong className="text-slate-200">Root cause:</strong> {inv.root_cause}</p>
                <p className="mt-1 text-slate-400"><strong className="text-slate-300">Impact:</strong> {inv.impact}</p>
                {inv.trace_steps.length > 0 && (
                  <ul className="mt-2 list-disc space-y-0.5 pl-5 text-slate-400">
                    {inv.trace_steps.map((step, i) => <li key={i}>{step}</li>)}
                  </ul>
                )}
                {inv.related_tests.length > 0 && (
                  <p className="mt-2 text-[11px] text-slate-400">Related tests: <span className="font-mono text-cyan-300">{inv.related_tests.join(', ')}</span></p>
                )}
                <div className="mt-2 space-y-1">
                  {inv.evidence.map((ev, i) => (
                    <div key={i} className="rounded border border-slate-800 bg-slate-900/60 p-2">
                      <div className="font-mono text-[10px] text-cyan-300">{ev.kind} · {ev.file_path}:{ev.line_start}-{ev.line_end} · {ev.relation}</div>
                      <pre className="mt-1 overflow-x-auto whitespace-pre-wrap font-mono text-[11px] text-slate-300">{ev.excerpt}</pre>
                    </div>
                  ))}
                </div>
              </article>
            ))}
          </div>
        )}
      </Card>

      <Card title={`Repository Review Memory (${repoKey})`}>
        <div className="mb-3 flex flex-wrap items-end gap-2">
          <label className="min-w-[240px] flex-1 text-xs text-slate-300">
            Add coding convention for this repository
            <input
              value={conventions}
              onChange={(e) => setConventions(e.target.value)}
              placeholder="e.g. All DB access uses parameterized queries"
              className="mt-1 w-full rounded border border-slate-700 bg-slate-950 px-2 py-1.5 text-xs text-white"
            />
          </label>
          <button type="button" onClick={() => void saveConvention()} className="rounded bg-cyan-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-cyan-500">
            Save convention
          </button>
          <button type="button" onClick={() => setMemoryRefresh((n) => n + 1)} className="rounded border border-slate-700 px-3 py-1.5 text-xs text-slate-200 hover:border-cyan-400">
            Refresh memory
          </button>
        </div>
        {memoryError && <p className="mb-2 text-xs text-rose-300">{memoryError}</p>}
        {entries.length === 0 ? (
          <p className="text-xs text-slate-400">No memory records for this repository. Feedback and history add records.</p>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead className="border-b border-slate-800 text-slate-400">
                <tr><th className="py-2">Kind</th><th>Title</th><th>Summary</th><th>Expires</th><th /></tr>
              </thead>
              <tbody className="divide-y divide-slate-800">
                {entries.map((entry) => (
                  <tr key={entry.memory_id}>
                    <td className="py-2 font-mono text-cyan-300">{entry.kind}</td>
                    <td className="text-slate-200">{entry.title}</td>
                    <td className="text-slate-400">{entry.summary.slice(0, 120)}</td>
                    <td className="font-mono text-[10px] text-slate-500">{entry.expires_at?.slice(0, 19) ?? 'never'}</td>
                    <td>
                      <button type="button" onClick={() => void deleteEntry(entry.memory_id)} className="rounded border border-slate-700 px-2 py-0.5 text-[11px] text-slate-300 hover:border-rose-400">
                        Delete
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>
    </div>
  );
}

export function FixesPanel({
  run,
  defaultWorkspace,
  onNotice,
  onError,
  onRefresh,
}: {
  run: ReviewResult | null;
  defaultWorkspace: string;
  onNotice: (message: string) => void;
  onError: (message: string) => void;
  onRefresh: () => Promise<void>;
}) {
  const [applying, setApplying] = useState<string | null>(null);

  if (!run) {
    return <Card title="Suggested Patches & Regression Analysis">No active run selected.</Card>;
  }

  async function applyProposal(proposal: FixProposal) {
    if (!run) return;
    const workspace = window.prompt(
      `Enter the local workspace path to apply ${proposal.proposal_id} to ${proposal.file_path}:`,
      defaultWorkspace
    );
    if (!workspace) return;
    if (!window.confirm(`Human approval required. Apply this validated patch to ${proposal.file_path} in ${workspace}?`)) {
      return;
    }
    setApplying(proposal.proposal_id);
    try {
      const res = await api.applyFix(run.run_id, proposal.proposal_id, workspace);
      onNotice(`Applied fix ${res.proposal.proposal_id} (${res.proposal.status}). Review the change in Git before committing.`);
      await onRefresh();
    } catch (err) {
      onError(err instanceof Error ? err.message : 'Fix application failed');
    } finally {
      setApplying(null);
    }
  }

  const regression = run.regression_analysis;

  return (
    <div className="space-y-4">
      <Card title="Intelligent Regression Analysis">
        {!regression ? (
          <p className="text-xs text-slate-400">Regression analysis did not run for this review.</p>
        ) : (
          <div className="space-y-3 text-xs">
            <div className="flex flex-wrap items-center gap-2">
              <Badge label={`RISK ${regression.risk_level.toUpperCase()}`} />
              <span className="text-slate-300">{regression.summary}</span>
            </div>
            <div className="flex flex-wrap gap-2 font-mono text-[11px] text-slate-400">
              {Object.entries(regression.checks_run).map(([key, value]) => (
                <span key={key} className="rounded border border-slate-800 bg-slate-950 px-2 py-0.5">{key}: {value}</span>
              ))}
            </div>
            {regression.issues.length === 0 ? (
              <p className="text-slate-400">No deterministic regression issues found. AI agents may still report behavior risks in Findings.</p>
            ) : (
              regression.issues.map((issue) => (
                <article key={issue.issue_id} className="rounded border border-slate-800 bg-slate-950 p-3">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="rounded border border-amber-500/50 bg-amber-500/15 px-1.5 py-0.5 font-mono text-[10px] text-amber-200">{issue.severity}</span>
                    <span className="font-mono text-slate-400">{issue.kind}</span>
                    <span className="font-semibold text-white">{issue.title}</span>
                    <span className="font-mono text-slate-500">{issue.file_path}:{issue.line_start}</span>
                  </div>
                  <p className="mt-1 text-slate-300">{issue.description}</p>
                  {issue.evidence_snippet && (
                    <pre className="mt-1 overflow-x-auto rounded border border-slate-800 bg-slate-900 p-2 font-mono text-[11px] text-cyan-200">{issue.evidence_snippet}</pre>
                  )}
                  {issue.related_tests.length > 0 && (
                    <p className="mt-1 text-[11px] text-slate-400">Related tests: <span className="font-mono text-cyan-300">{issue.related_tests.join(', ')}</span></p>
                  )}
                </article>
              ))
            )}
          </div>
        )}
      </Card>

      <Card title={`Suggested Patch Viewer (${run.fix_proposals.length})`}>
        {run.fix_proposals.length === 0 ? (
          <p className="text-xs text-slate-400">No fix proposals generated. Fixes need an eligible finding and a local workspace. Scanner-only runs skip fixes.</p>
        ) : (
          <div className="space-y-3">
            {run.fix_proposals.map((proposal) => {
              const canApply = ['PROPOSED', 'VALIDATED', 'TESTS_PASSED'].includes(proposal.status) && proposal.test_status !== 'FAILED';
              return (
                <article key={proposal.proposal_id} className="rounded border border-slate-800 bg-slate-950 p-3 text-xs">
                  <div className="flex flex-wrap items-center gap-2">
                    <Badge label={proposal.status} />
                    <span className="font-mono text-slate-300">{proposal.file_path}</span>
                    <span className="font-mono text-slate-500">{proposal.finding_id}</span>
                    <span className="rounded border border-cyan-500/40 bg-cyan-500/10 px-1.5 py-0.5 font-mono text-[10px] text-cyan-200">
                      {proposal.dry_run ? 'DRY RUN · ' : ''}HUMAN APPROVAL REQUIRED
                    </span>
                  </div>
                  {proposal.explanation && <p className="mt-1 text-slate-300">{proposal.explanation}</p>}
                  <div className="mt-2 flex flex-wrap gap-2 font-mono text-[11px] text-slate-400">
                    <span>tests: <strong className="text-slate-200">{proposal.test_status}</strong></span>
                    <span>regression check: <strong className="text-slate-200">{proposal.regression_check}</strong></span>
                    {proposal.test_command.length > 0 && <span>command: {proposal.test_command.join(' ')}</span>}
                  </div>
                  {proposal.validation_error && <p className="mt-1 text-rose-300">{proposal.validation_error}</p>}
                  {proposal.unified_diff && (
                    <pre className="mt-2 max-h-80 overflow-auto rounded border border-slate-800 bg-slate-900 p-2 font-mono text-[11px] text-slate-200">{proposal.unified_diff}</pre>
                  )}
                  {proposal.test_output && (
                    <details className="mt-2 text-[11px] text-slate-400">
                      <summary className="cursor-pointer">Isolated test output</summary>
                      <pre className="mt-1 overflow-x-auto whitespace-pre-wrap rounded border border-slate-800 bg-slate-900 p-2">{proposal.test_output}</pre>
                    </details>
                  )}
                  {proposal.approved_by && (
                    <p className="mt-1 text-[11px] text-emerald-300">Approved by {proposal.approved_by} at {proposal.approved_at}</p>
                  )}
                  <div className="mt-2">
                    <button
                      type="button"
                      disabled={!canApply || applying === proposal.proposal_id}
                      onClick={() => void applyProposal(proposal)}
                      className="rounded bg-cyan-600 px-2.5 py-1 text-[11px] font-semibold text-white hover:bg-cyan-500 disabled:cursor-not-allowed disabled:opacity-40"
                    >
                      {applying === proposal.proposal_id ? 'Applying…' : 'Review & Apply Fix (requires approval)'}
                    </button>
                  </div>
                </article>
              );
            })}
          </div>
        )}
      </Card>
    </div>
  );
}
