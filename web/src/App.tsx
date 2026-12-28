import { useEffect, useMemo, useState } from 'react';
import {
  Activity,
  AlertTriangle,
  Brain,
  Bot,
  CheckCircle2,
  Cpu,
  FileCode2,
  GitBranch,
  Home,
  Lock,
  Play,
  Server,
  ShieldAlert,
  Terminal,
  Wrench,
} from 'lucide-react';
import { api } from './api';
import { AgentsPanel, FixesPanel } from './IntelligencePanels';
import { AutoFixPanel } from './AutoFixPanel';
import { AutonomousPanel } from './AutonomousPanel';
import type { ProvenanceLabel, ReadyStatus, ReviewResult, RunSummary, SafeConfig, Screen } from './types';

const NAV_ITEMS: { id: Screen; label: string; icon: typeof Home }[] = [
  { id: 'landing', label: 'Landing', icon: Home },
  { id: 'setup', label: 'Developer Setup', icon: Terminal },
  { id: 'connections', label: 'Git Connections', icon: GitBranch },
  { id: 'overview', label: 'Review Overview', icon: Activity },
  { id: 'detail', label: 'PR Review Detail', icon: FileCode2 },
  { id: 'files', label: 'File Status Ledger', icon: CheckCircle2 },
  { id: 'findings', label: 'Findings', icon: AlertTriangle },
  { id: 'autofix', label: 'Auto-Fix Engine', icon: Wrench },
  { id: 'autonomous', label: 'Autonomous Intel', icon: Bot },
  { id: 'security', label: 'Security Results', icon: ShieldAlert },
  { id: 'agents', label: 'Agent Intelligence', icon: Brain },
  { id: 'fixes', label: 'Fixes & Regressions', icon: Wrench },
  { id: 'models', label: 'Model Config', icon: Cpu },
  { id: 'selfhost', label: 'Self-Hosting', icon: Server },
];

const SEV_STYLE: Record<string, string> = {
  critical: 'border-rose-500/50 bg-rose-500/15 text-rose-200',
  high: 'border-orange-500/50 bg-orange-500/15 text-orange-200',
  medium: 'border-amber-500/50 bg-amber-500/15 text-amber-200',
  low: 'border-sky-500/50 bg-sky-500/15 text-sky-200',
  info: 'border-slate-600 bg-slate-800 text-slate-200',
};

const PROV_STYLE: Record<ProvenanceLabel, string> = {
  CONFIRMED_SCANNER_FINDING: 'border-emerald-500/50 bg-emerald-500/15 text-emerald-200',
  AI_SUGGESTED_FINDING: 'border-cyan-500/50 bg-cyan-500/15 text-cyan-200',
  REQUIRES_MANUAL_VERIFICATION: 'border-amber-500/50 bg-amber-500/15 text-amber-200',
};

const STATUS_STYLE: Record<string, string> = {
  REVIEWED: 'border-emerald-500/40 bg-emerald-500/10 text-emerald-300',
  EXCLUDED: 'border-slate-600 bg-slate-800 text-slate-300',
  FAILED: 'border-rose-500/50 bg-rose-500/15 text-rose-300',
  PENDING: 'border-amber-500/50 bg-amber-500/15 text-amber-300',
};

function Card({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <section className="rounded-lg border border-slate-800 bg-slate-900/70 p-4">
      <h2 className="mb-3 text-sm font-semibold uppercase tracking-wide text-slate-200">{title}</h2>
      {children}
    </section>
  );
}

export default function App() {
  const [screen, setScreen] = useState<Screen>('landing');
  const [ready, setReady] = useState<ReadyStatus | null>(null);
  const [config, setConfig] = useState<SafeConfig | null>(null);
  const [runs, setRuns] = useState<RunSummary[]>([]);
  const [activeRun, setActiveRun] = useState<ReviewResult | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const [fileFilter, setFileFilter] = useState<string>('ALL');
  const [sevFilter, setSevFilter] = useState<string>('ALL');
  const [provFilter, setProvFilter] = useState<string>('ALL');
  const [patchPath, setPatchPath] = useState('');
  const [repoPath, setRepoPath] = useState('.');
  const [modelOverride, setModelOverride] = useState<'mock' | 'ollama'>('mock');

  async function refreshAll() {
    setError(null);
    try {
      const [r, c, rl] = await Promise.all([api.ready(), api.config(), api.listRuns()]);
      setReady(r);
      setConfig(c);
      setRuns(rl.runs);
      if (!activeRun && rl.runs.length > 0) {
        setActiveRun(await api.getRun(rl.runs[0].run_id));
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load PR Sentinel API');
    }
  }

  useEffect(() => {
    void refreshAll();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  async function selectRun(runId: string) {
    setLoading(true);
    setError(null);
    try {
      setActiveRun(await api.getRun(runId));
      setScreen('detail');
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load run');
    } finally {
      setLoading(false);
    }
  }

  async function triggerLocalReview() {
    setLoading(true);
    setError(null);
    setNotice(null);
    try {
      const res = await api.triggerRun({
        patch_path: patchPath.trim() || undefined,
        local_repo_path: patchPath.trim() ? undefined : repoPath.trim() || '.',
        model_provider: modelOverride,
      });
      setActiveRun(res);
      const rl = await api.listRuns();
      setRuns(rl.runs);
      setNotice(`Run ${res.run_id} completed with status ${res.status}.`);
      setScreen('detail');
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Review failed');
    } finally {
      setLoading(false);
    }
  }

  async function submitFeedback(findingId: string, verdict: string) {
    if (!activeRun) return;
    try {
      await api.sendFeedback(activeRun.run_id, findingId, verdict);
      setNotice(`Recorded '${verdict}' feedback for ${findingId}.`);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Feedback failed');
    }
  }

  async function refreshActiveRun() {
    if (!activeRun) return;
    try {
      setActiveRun(await api.getRun(activeRun.run_id));
      const rl = await api.listRuns();
      setRuns(rl.runs);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to refresh run');
    }
  }

  const filteredFiles = useMemo(() => {
    if (!activeRun) return [];
    return activeRun.file_statuses.filter((f) => fileFilter === 'ALL' || f.status === fileFilter);
  }, [activeRun, fileFilter]);

  const filteredFindings = useMemo(() => {
    if (!activeRun) return [];
    return activeRun.findings.filter(
      (f) => (sevFilter === 'ALL' || f.severity === sevFilter) && (provFilter === 'ALL' || f.provenance === provFilter)
    );
  }, [activeRun, sevFilter, provFilter]);

  const securityFindings = useMemo(() => {
    if (!activeRun) return [];
    return activeRun.findings.filter((f) => ['security', 'secret', 'dependency'].includes(f.category));
  }, [activeRun]);

  return (
    <div className="flex min-h-screen flex-col bg-slate-950 text-slate-100 md:flex-row">
      <aside className="w-full shrink-0 border-b border-slate-800 bg-slate-950 md:w-64 md:border-b-0 md:border-r">
        <div className="flex items-center gap-2 border-b border-slate-800 px-4 py-4">
          <Lock className="h-5 w-5 text-cyan-400" aria-hidden="true" />
          <div>
            <div className="text-sm font-bold tracking-tight text-white">PR Sentinel</div>
            <div className="text-[11px] text-slate-400">Open-Source · Local-First</div>
          </div>
        </div>
        <nav aria-label="Primary navigation" className="grid grid-cols-2 gap-1 p-2 md:grid-cols-1">
          {NAV_ITEMS.map(({ id, label, icon: Icon }) => (
            <button
              key={id}
              type="button"
              onClick={() => setScreen(id)}
              aria-current={screen === id ? 'page' : undefined}
              className={`flex items-center gap-2 rounded-md px-3 py-2 text-left text-xs font-medium transition ${
                screen === id
                  ? 'bg-cyan-500/20 text-cyan-200 ring-1 ring-cyan-500/40'
                  : 'text-slate-300 hover:bg-slate-900 hover:text-white'
              }`}
            >
              <Icon className="h-4 w-4 shrink-0" aria-hidden="true" />
              <span className="truncate">{label}</span>
            </button>
          ))}
        </nav>
      </aside>

      <main className="min-w-0 flex-1 space-y-4 p-4 md:p-6">
        <header className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-800 pb-3">
          <div>
            <h1 className="text-lg font-semibold text-white">
              {NAV_ITEMS.find((n) => n.id === screen)?.label}
            </h1>
            {activeRun && (
              <p className="text-xs text-slate-400">
                Active run: <code className="text-cyan-300">{activeRun.run_id}</code> · {activeRun.change.repo.display_name} ·{' '}
                {activeRun.status}
                {activeRun.partial ? ' (PARTIAL)' : ''}
              </p>
            )}
          </div>
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={() => void refreshAll()}
              className="rounded border border-slate-700 bg-slate-900 px-3 py-1.5 text-xs text-slate-200 hover:border-cyan-400"
            >
              Refresh
            </button>
          </div>
        </header>

        {error && (
          <div role="alert" className="rounded-md border border-rose-500/50 bg-rose-950/60 px-3 py-2 text-xs text-rose-200">
            {error}
          </div>
        )}
        {notice && (
          <div role="status" className="rounded-md border border-emerald-500/40 bg-emerald-950/40 px-3 py-2 text-xs text-emerald-200">
            {notice}
          </div>
        )}
        {loading && <div className="text-xs text-cyan-300">Processing…</div>}

        {screen === 'landing' && (
          <div className="space-y-4">
            <Card title="Auditable, Local-First AI Code Review">
              <p className="text-sm text-slate-300">
                PR Sentinel reviews small and large pull/merge requests with explicit per-file completeness tracking,
                deterministic evidence validation, and hybrid security analysis across GitHub, GitLab, and Bitbucket.
              </p>
              <div className="mt-4 grid gap-3 sm:grid-cols-3">
                <div className="rounded border border-slate-800 bg-slate-950 p-3">
                  <div className="text-xs font-semibold text-cyan-300">Zero Silent Skips</div>
                  <p className="mt-1 text-xs text-slate-400">
                    Every changed file is explicitly marked REVIEWED, EXCLUDED (reason), FAILED (reason), or PENDING.
                  </p>
                </div>
                <div className="rounded border border-slate-800 bg-slate-950 p-3">
                  <div className="text-xs font-semibold text-emerald-300">Evidence-Validated Bugs</div>
                  <p className="mt-1 text-xs text-slate-400">
                    Findings verify file paths, line bounds, and verbatim code snippets before surfacing. Confidence is labeled as an uncalibrated heuristic.
                  </p>
                </div>
                <div className="rounded border border-slate-800 bg-slate-950 p-3">
                  <div className="text-xs font-semibold text-amber-300">Hybrid Security Provenance</div>
                  <p className="mt-1 text-xs text-slate-400">
                    Deterministic scanner findings stay strictly separated from AI suggestions and manual-verification items.
                  </p>
                </div>
              </div>
              <div className="mt-4 flex flex-wrap gap-2">
                <button
                  type="button"
                  onClick={() => setScreen('overview')}
                  className="rounded bg-cyan-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-cyan-500"
                >
                  Open Review Overview
                </button>
                <button
                  type="button"
                  onClick={() => setScreen('setup')}
                  className="rounded border border-slate-700 px-3 py-1.5 text-xs text-slate-200 hover:border-cyan-400"
                >
                  Developer Setup Guide
                </button>
              </div>
            </Card>
          </div>
        )}

        {screen === 'setup' && (
          <Card title="Developer Setup (₹0 Local Path)">
            <pre className="overflow-x-auto rounded border border-slate-800 bg-slate-950 p-3 text-xs text-cyan-200">
{`python -m venv .venv
.venv/Scripts/python -m pip install -e ".[ast,server,dev]"
pr-sentinel doctor
pr-sentinel review --provider local --repo-path . --model-provider mock --format markdown
pr-sentinel serve --host 127.0.0.1 --port 8088`}
            </pre>
            <p className="mt-3 text-xs text-slate-400">
              Hardware note: CPU-only 16 GB RAM hosts run deterministic mock tests and 3B–7B quantized Ollama models comfortably for small diffs; larger PR LLM reviews benefit from a GPU or opt-in OpenAI-compatible endpoint.
            </p>
          </Card>
        )}

        {screen === 'connections' && (
          <Card title="Git Provider Adapter Status">
            {!ready ? (
              <p className="text-xs text-slate-400">Loading provider status…</p>
            ) : (
              <table className="w-full text-left text-xs">
                <thead className="border-b border-slate-800 text-slate-400">
                  <tr>
                    <th className="py-2">Provider</th>
                    <th>Status</th>
                    <th>Token Configured</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-800">
                  {ready.git_providers.map((gp) => {
                    const tokSet =
                      gp.name === 'github'
                        ? config?.github_token_set
                        : gp.name === 'gitlab'
                          ? config?.gitlab_token_set
                          : gp.name === 'bitbucket'
                            ? config?.bitbucket_token_set
                            : false;
                    return (
                      <tr key={gp.name}>
                        <td className="py-2 font-mono text-white">{gp.name}</td>
                        <td>
                          <span className="rounded border border-slate-700 bg-slate-800 px-2 py-0.5 font-mono text-[11px] text-cyan-200">
                            {gp.status}
                          </span>
                        </td>
                        <td className="text-slate-300">{gp.name === 'local' ? 'Not required' : tokSet ? 'Yes (hidden)' : 'No'}</td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            )}
            <p className="mt-3 text-xs text-slate-400">
              GitHub, GitLab, and Bitbucket adapters are implemented and verified with mocked API contract tests; live verification requires authorized tokens via environment variables (never hardcoded).
            </p>
          </Card>
        )}

        {screen === 'overview' && (
          <div className="space-y-4">
            <Card title="Run Local Review">
              <div className="grid gap-3 sm:grid-cols-3">
                <label className="text-xs text-slate-300">
                  Local repo path
                  <input
                    value={repoPath}
                    onChange={(e) => setRepoPath(e.target.value)}
                    className="mt-1 w-full rounded border border-slate-700 bg-slate-950 px-2 py-1.5 font-mono text-xs text-white"
                  />
                </label>
                <label className="text-xs text-slate-300">
                  Or standalone .patch file
                  <input
                    value={patchPath}
                    onChange={(e) => setPatchPath(e.target.value)}
                    placeholder="optional path/to/pr.patch"
                    className="mt-1 w-full rounded border border-slate-700 bg-slate-950 px-2 py-1.5 font-mono text-xs text-white"
                  />
                </label>
                <label className="text-xs text-slate-300">
                  Model provider
                  <select
                    value={modelOverride}
                    onChange={(e) => setModelOverride(e.target.value as 'mock' | 'ollama')}
                    className="mt-1 w-full rounded border border-slate-700 bg-slate-950 px-2 py-1.5 text-xs text-white"
                  >
                    <option value="mock">mock (deterministic offline)</option>
                    <option value="ollama">ollama (local LLM)</option>
                  </select>
                </label>
              </div>
              <button
                type="button"
                disabled={loading}
                onClick={() => void triggerLocalReview()}
                className="mt-3 inline-flex items-center gap-1.5 rounded bg-cyan-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-cyan-500 disabled:opacity-50"
              >
                <Play className="h-3.5 w-3.5" aria-hidden="true" /> Start Review
              </button>
            </Card>

            {activeRun && (
              <div className="grid gap-3 md:grid-cols-2">
                <Card title="Risk Score & Agent Summary">
                  <div className="grid grid-cols-2 gap-2 text-xs sm:grid-cols-4">
                    <div className="rounded border border-slate-800 bg-slate-950 p-3">
                      <div className="text-[11px] uppercase text-slate-400">Risk Score</div>
                      <div className="mt-1 font-mono text-xl font-bold text-white">{activeRun.risk_score.toFixed(1)} / 100</div>
                    </div>
                    <div className="rounded border border-slate-800 bg-slate-950 p-3">
                      <div className="text-[11px] uppercase text-slate-400">Agents</div>
                      <div className="mt-1 font-mono text-xl font-bold text-cyan-200">{activeRun.agent_runs.length}</div>
                    </div>
                    <div className="rounded border border-slate-800 bg-slate-950 p-3">
                      <div className="text-[11px] uppercase text-slate-400">Investigations</div>
                      <div className="mt-1 font-mono text-xl font-bold text-emerald-200">{activeRun.investigations.length}</div>
                    </div>
                    <div className="rounded border border-slate-800 bg-slate-950 p-3">
                      <div className="text-[11px] uppercase text-slate-400">Fix Proposals</div>
                      <div className="mt-1 font-mono text-xl font-bold text-amber-200">{activeRun.fix_proposals.length}</div>
                    </div>
                  </div>
                  <div className="mt-3 flex flex-wrap gap-2">
                    <button type="button" onClick={() => setScreen('agents')} className="rounded border border-slate-700 px-2.5 py-1 text-xs text-cyan-300 hover:border-cyan-400">Agent Intelligence</button>
                    <button type="button" onClick={() => setScreen('fixes')} className="rounded border border-slate-700 px-2.5 py-1 text-xs text-cyan-300 hover:border-cyan-400">Fixes & Regressions</button>
                  </div>
                </Card>
                <Card title="Finding Severity Distribution">
                  <div className="space-y-1.5 text-xs">
                    {['critical', 'high', 'medium', 'low', 'info'].map((level) => {
                      const count = activeRun.severity_distribution[level] ?? 0;
                      const max = Math.max(1, ...Object.values(activeRun.severity_distribution));
                      return (
                        <div key={level} className="flex items-center gap-2">
                          <span className="w-16 font-mono text-[11px] uppercase text-slate-400">{level}</span>
                          <div className="h-2 flex-1 rounded bg-slate-800">
                            <div className={`h-2 rounded ${SEV_STYLE[level]?.split(' ')[0] ?? 'bg-cyan-500'}`} style={{ width: `${(count / max) * 100}%` }} />
                          </div>
                          <span className="w-6 text-right font-mono text-slate-300">{count}</span>
                        </div>
                      );
                    })}
                  </div>
                </Card>
              </div>
            )}

            <Card title={`Stored Review Runs (${runs.length})`}>
              {runs.length === 0 ? (
                <p className="text-xs text-slate-400">No review runs recorded yet. Trigger a local review above or run the CLI.</p>
              ) : (
                <div className="overflow-x-auto">
                  <table className="w-full text-left text-xs">
                    <thead className="border-b border-slate-800 text-slate-400">
                      <tr>
                        <th className="py-2">Run ID</th>
                        <th>Repo</th>
                        <th>Status</th>
                        <th>Risk</th>
                        <th>Model</th>
                        <th>Started</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-800">
                      {runs.map((r) => (
                        <tr key={r.run_id} className="hover:bg-slate-800/40">
                          <td className="py-2">
                            <button
                              type="button"
                              onClick={() => void selectRun(r.run_id)}
                              className="font-mono text-cyan-300 underline-offset-2 hover:underline"
                            >
                              {r.run_id}
                            </button>
                          </td>
                          <td>{r.repo_ref}</td>
                          <td>
                            <span className={`rounded border px-1.5 py-0.5 font-mono text-[10px] ${r.partial ? STATUS_STYLE.PENDING : STATUS_STYLE.REVIEWED}`}>
                              {r.status}
                            </span>
                          </td>
                          <td className="font-mono text-amber-200">{r.risk_score !== undefined ? r.risk_score.toFixed(1) : '—'}</td>
                          <td className="font-mono text-slate-300">{r.model_provider}/{r.model_name}</td>
                          <td className="text-slate-400">{r.started_at.slice(0, 19)}Z</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </Card>
          </div>
        )}

        {screen === 'detail' && (
          <Card title="Pull Request Review Detail">
            {!activeRun ? (
              <p className="text-xs text-slate-400">Select or trigger a run from Review Overview first.</p>
            ) : (
              <div className="space-y-4">
                {activeRun.partial && (
                  <div className="rounded border border-amber-500/50 bg-amber-950/40 px-3 py-2 text-xs text-amber-200">
                    Partial result: {activeRun.completeness.failed_files} failed, {activeRun.completeness.pending_files} pending. Resume via <code>pr-sentinel review --resume {activeRun.run_id}</code>.
                  </div>
                )}
                <div className="grid grid-cols-2 gap-2 sm:grid-cols-5">
                  {[
                    ['Total Files', activeRun.completeness.total_files],
                    ['Reviewed', activeRun.completeness.reviewed_files],
                    ['Excluded', activeRun.completeness.excluded_files],
                    ['Failed', activeRun.completeness.failed_files],
                    ['Pending', activeRun.completeness.pending_files],
                  ].map(([k, v]) => (
                    <div key={String(k)} className="rounded border border-slate-800 bg-slate-950 p-3">
                      <div className="text-[11px] uppercase text-slate-400">{k}</div>
                      <div className="mt-1 font-mono text-xl font-bold text-white">{v}</div>
                    </div>
                  ))}
                </div>
                <div className="grid grid-cols-2 gap-2 text-xs text-slate-300 sm:grid-cols-4">
                  <div>Findings: <strong className="text-white">{activeRun.findings.length}</strong></div>
                  <div>Rejected/Filtered: <strong className="text-white">{activeRun.rejected_findings.length}</strong></div>
                  <div>Duplicates merged: <strong className="text-white">{activeRun.metrics.duplicates_merged}</strong></div>
                  <div>Wall time: <strong className="text-white">{activeRun.metrics.wall_time_s}s</strong></div>
                </div>
                <div className="flex flex-wrap gap-2">
                  {(['markdown', 'json', 'sarif', 'codeclimate'] as const).map((fmt) => (
                    <a
                      key={fmt}
                      href={api.exportUrl(activeRun.run_id, fmt)}
                      target="_blank"
                      rel="noreferrer"
                      className="rounded border border-slate-700 bg-slate-950 px-2.5 py-1 text-xs text-cyan-300 hover:border-cyan-400"
                    >
                      Export {fmt.toUpperCase()}
                    </a>
                  ))}
                </div>
                <p className="text-[11px] text-slate-400">{activeRun.security_disclaimer}</p>
              </div>
            )}
          </Card>
        )}

        {screen === 'files' && (
          <Card title="Changed-File Processing Status Ledger">
            {!activeRun ? (
              <p className="text-xs text-slate-400">No active run selected.</p>
            ) : (
              <div className="space-y-3">
                <div className="flex flex-wrap gap-1">
                  {['ALL', 'REVIEWED', 'EXCLUDED', 'FAILED', 'PENDING'].map((st) => (
                    <button
                      key={st}
                      type="button"
                      onClick={() => setFileFilter(st)}
                      className={`rounded px-2.5 py-1 text-xs font-mono ${
                        fileFilter === st ? 'bg-cyan-600 text-white' : 'bg-slate-800 text-slate-300 hover:bg-slate-700'
                      }`}
                    >
                      {st}
                    </button>
                  ))}
                </div>
                <div className="overflow-x-auto">
                  <table className="w-full text-left text-xs">
                    <thead className="border-b border-slate-800 text-slate-400">
                      <tr>
                        <th className="py-2">File Path</th>
                        <th>Status</th>
                        <th>Class</th>
                        <th>Parse</th>
                        <th>+/-</th>
                        <th>Reason</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-800">
                      {filteredFiles.map((f) => (
                        <tr key={f.file_path}>
                          <td className="py-2 font-mono text-slate-100">{f.file_path}</td>
                          <td>
                            <span className={`rounded border px-1.5 py-0.5 font-mono text-[10px] ${STATUS_STYLE[f.status]}`}>
                              {f.status}
                            </span>
                          </td>
                          <td className="text-slate-300">{f.classification}</td>
                          <td className="font-mono text-slate-400">{f.parse_mode}</td>
                          <td className="font-mono text-slate-400">+{f.lines_added}/-{f.lines_deleted}</td>
                          <td className="text-slate-300">{f.reason_code ? `${f.reason_code}: ${f.reason_detail ?? ''}` : '—'}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>
            )}
          </Card>
        )}

        {screen === 'findings' && (
          <Card title="Evidence-Backed Findings">
            {!activeRun ? (
              <p className="text-xs text-slate-400">No active run selected.</p>
            ) : (
              <div className="space-y-3">
                <div className="flex flex-wrap gap-2">
                  <select value={sevFilter} onChange={(e) => setSevFilter(e.target.value)} aria-label="Filter severity" className="rounded border border-slate-700 bg-slate-950 px-2 py-1 text-xs">
                    <option value="ALL">All severities</option>
                    {['critical', 'high', 'medium', 'low', 'info'].map((s) => (
                      <option key={s} value={s}>{s}</option>
                    ))}
                  </select>
                  <select value={provFilter} onChange={(e) => setProvFilter(e.target.value)} aria-label="Filter provenance" className="rounded border border-slate-700 bg-slate-950 px-2 py-1 text-xs">
                    <option value="ALL">All provenance</option>
                    <option value="CONFIRMED_SCANNER_FINDING">CONFIRMED_SCANNER_FINDING</option>
                    <option value="AI_SUGGESTED_FINDING">AI_SUGGESTED_FINDING</option>
                    <option value="REQUIRES_MANUAL_VERIFICATION">REQUIRES_MANUAL_VERIFICATION</option>
                  </select>
                </div>
                {filteredFindings.length === 0 ? (
                  <p className="text-xs text-slate-400">No findings match the current filter.</p>
                ) : (
                  filteredFindings.map((f) => (
                    <article key={f.finding_id} className="rounded-md border border-slate-800 bg-slate-950 p-3 text-xs">
                      <div className="flex flex-wrap items-center gap-2">
                        <span className={`rounded border px-1.5 py-0.5 font-mono text-[10px] uppercase ${SEV_STYLE[f.severity]}`}>
                          {f.severity}
                        </span>
                        <span className={`rounded border px-1.5 py-0.5 font-mono text-[10px] ${PROV_STYLE[f.provenance]}`}>
                          {f.provenance}
                        </span>
                        <span className="rounded border border-slate-700 bg-slate-900 px-1.5 py-0.5 font-mono text-[10px] text-slate-200">
                          {f.status}
                        </span>
                        <span className="font-mono text-slate-400">
                          {f.file_path}:{f.line_start}{f.line_end !== f.line_start ? `-${f.line_end}` : ''}
                        </span>
                        <span className="text-slate-400">confidence: {Math.round(f.confidence_score * 100)}% ({f.confidence_label}, uncalibrated)</span>
                        {f.agents.length > 0 && <span className="font-mono text-[10px] text-cyan-300">agents: {f.agents.join(', ')}</span>}
                      </div>
                      <h3 className="mt-2 text-sm font-semibold text-white">{f.title}</h3>
                      <p className="mt-1 text-slate-300">{f.description}</p>
                      <p className="mt-1 text-slate-400"><strong className="text-slate-300">Root cause:</strong> {f.root_cause || f.description}</p>
                      <p className="mt-1 text-slate-400"><strong className="text-slate-300">Impact:</strong> {f.impact || f.why_it_matters}</p>
                      <p className="mt-1 text-slate-400"><strong className="text-slate-300">Validation:</strong> {f.validation_method || 'Inspect cited evidence and run related tests.'}</p>
                      {f.related_tests.length > 0 && (
                        <p className="mt-1 text-[11px] text-slate-400"><strong className="text-slate-300">Related tests:</strong> <span className="font-mono text-cyan-300">{f.related_tests.join(', ')}</span></p>
                      )}
                      {f.consensus_note && <p className="mt-1 text-[11px] text-amber-300">Consensus: {f.consensus_note}</p>}
                      {f.suggested_remediation && (
                        <p className="mt-1 text-emerald-300"><strong>Recommended fix:</strong> {f.suggested_remediation}</p>
                      )}
                      <div className="mt-2 text-[11px] uppercase text-slate-500">Evidence</div>
                      <pre className="mt-1 overflow-x-auto rounded border border-slate-800 bg-slate-900 p-2 font-mono text-[11px] text-cyan-200">
                        {f.evidence_snippet}
                      </pre>
                      <div className="mt-2 flex flex-wrap gap-1.5">
                        {(['valid', 'false_positive', 'wont_fix'] as const).map((v) => (
                          <button
                            key={v}
                            type="button"
                            onClick={() => void submitFeedback(f.finding_id, v)}
                            className="rounded border border-slate-700 px-2 py-0.5 text-[11px] text-slate-300 hover:border-cyan-400"
                          >
                            Mark {v}
                          </button>
                        ))}
                      </div>
                    </article>
                  ))
                )}
              </div>
            )}
          </Card>
        )}

        {screen === 'autofix' && (
          <AutoFixPanel
            activeRun={activeRun}
            workspacePath={repoPath}
            modelProvider={modelOverride}
            onNotice={setNotice}
            onError={setError}
          />
        )}

        {screen === 'autonomous' && (
          <AutonomousPanel
            workspacePath={repoPath}
            modelProvider={modelOverride}
            onNotice={setNotice}
            onError={setError}
          />
        )}

        {screen === 'security' && (
          <div className="space-y-4">
            <Card title="Scanner Execution Status">
              {!activeRun ? (
                <p className="text-xs text-slate-400">No active run selected.</p>
              ) : (
                <table className="w-full text-left text-xs">
                  <thead className="border-b border-slate-800 text-slate-400">
                    <tr>
                      <th className="py-2">Scanner</th>
                      <th>Status</th>
                      <th>Version</th>
                      <th>Findings</th>
                      <th>Note</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-800">
                    {activeRun.scanner_executions.map((sc) => (
                      <tr key={sc.tool_name}>
                        <td className="py-2 font-mono text-white">{sc.tool_name}</td>
                        <td className="font-mono text-amber-200">{sc.status}</td>
                        <td className="text-slate-400">{sc.tool_version}</td>
                        <td className="font-mono">{sc.findings_count}</td>
                        <td className="text-slate-400">{sc.error_summary || sc.ruleset_ref || '—'}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
            </Card>
            <Card title={`Security Findings (${securityFindings.length})`}>
              {securityFindings.length === 0 ? (
                <p className="text-xs text-slate-400">No security findings in active run (note scanner statuses above — NOT_INSTALLED is never a clean pass).</p>
              ) : (
                securityFindings.map((f) => (
                  <div key={f.finding_id} className="mb-2 rounded border border-slate-800 bg-slate-950 p-3 text-xs">
                    <span className={`rounded border px-1.5 py-0.5 font-mono text-[10px] ${PROV_STYLE[f.provenance]}`}>{f.provenance}</span>
                    <span className="ml-2 font-semibold text-white">{f.title}</span>
                    <div className="mt-1 font-mono text-slate-400">{f.file_path}:{f.line_start} · {f.cwe_id ?? f.rule_id ?? f.category}</div>
                  </div>
                ))
              )}
            </Card>
          </div>
        )}

        {screen === 'agents' && <AgentsPanel run={activeRun} />}

        {screen === 'fixes' && (
          <FixesPanel
            run={activeRun}
            defaultWorkspace={repoPath || '.'}
            onNotice={setNotice}
            onError={setError}
            onRefresh={refreshActiveRun}
          />
        )}

        {screen === 'models' && (
          <Card title="Model Provider Configuration (Secrets Redacted)">
            {!config || !ready ? (
              <p className="text-xs text-slate-400">Loading configuration…</p>
            ) : (
              <div className="space-y-2 text-xs text-slate-300">
                <div>Active provider: <code className="text-cyan-300">{config.model_provider}</code></div>
                <div>Model: <code className="text-cyan-300">{config.model_name}</code></div>
                <div>Ollama URL: <code>{config.ollama_base_url}</code></div>
                <div>Offline mode: <strong>{config.offline ? 'ON (external egress blocked)' : 'OFF'}</strong></div>
                <div>Health: <strong>{ready.model_health.available ? 'Available' : 'Unavailable'}</strong> — {ready.model_health.detail}</div>
              </div>
            )}
          </Card>
        )}

        {screen === 'selfhost' && (
          <Card title="Self-Hosting Instructions">
            <pre className="overflow-x-auto rounded border border-slate-800 bg-slate-950 p-3 text-xs text-emerald-200">
{`# Docker Compose (non-root, read-only rootfs, cap_drop: ALL)
docker compose --profile local-llm up -d

# Or run zero-Docker local CLI + SQLite
pr-sentinel review --provider local --repo-path /path/to/repo --offline`}
            </pre>
            <p className="mt-3 text-xs text-slate-400">
              See <code>SELF-HOSTING-PLAN.md</code> and <code>DEPLOYMENT-ARCHITECTURE.md</code> for air-gapped VPC and security isolation rules.
            </p>
          </Card>
        )}
      </main>
    </div>
  );
}
