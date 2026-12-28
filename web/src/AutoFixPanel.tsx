import { useEffect, useMemo, useState } from 'react';
import { Check, Eye, Play, RefreshCw, ShieldCheck, X } from 'lucide-react';
import { api } from './api';
import type { AutoFixMetrics, AutoFixProposal, FixAuditEntry, ReviewResult } from './types';

const STATUS_BADGE: Record<string, string> = {
  VALIDATED: 'border-emerald-500/50 bg-emerald-500/15 text-emerald-200',
  APPLIED: 'border-cyan-500/50 bg-cyan-500/15 text-cyan-200',
  GENERATED: 'border-sky-500/50 bg-sky-500/15 text-sky-200',
  VALIDATION_FAILED: 'border-rose-500/50 bg-rose-500/15 text-rose-200',
  REJECTED: 'border-slate-600 bg-slate-800 text-slate-300',
  PENDING: 'border-amber-500/50 bg-amber-500/15 text-amber-200',
};

const RISK_BADGE: Record<string, string> = {
  low: 'border-emerald-500/40 bg-emerald-500/10 text-emerald-200',
  medium: 'border-amber-500/40 bg-amber-500/10 text-amber-200',
  high: 'border-orange-500/50 bg-orange-500/15 text-orange-200',
  critical: 'border-rose-500/50 bg-rose-500/15 text-rose-200',
};

interface Props {
  activeRun: ReviewResult | null;
  workspacePath: string;
  modelProvider: 'mock' | 'ollama';
  onNotice: (msg: string) => void;
  onError: (msg: string) => void;
}

export function AutoFixPanel({ activeRun, workspacePath, modelProvider, onNotice, onError }: Props) {
  const [fixes, setFixes] = useState<AutoFixProposal[]>([]);
  const [metrics, setMetrics] = useState<AutoFixMetrics | null>(null);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [preview, setPreview] = useState<{ proposal: AutoFixProposal; audit: FixAuditEntry[] } | null>(null);
  const [sevFilter, setSevFilter] = useState('ALL');
  const [langFilter, setLangFilter] = useState('ALL');
  const [statusFilter, setStatusFilter] = useState('ALL');
  const [riskFilter, setRiskFilter] = useState('ALL');
  const [regenFeedback, setRegenFeedback] = useState('');
  const [wsInput, setWsInput] = useState(workspacePath || '.');

  async function refresh() {
    try {
      const [listRes, metRes] = await Promise.all([
        api.listFixes({
          run_id: activeRun?.run_id,
          severity: sevFilter,
          language: langFilter,
          status: statusFilter,
          risk_level: riskFilter,
        }),
        api.fixMetrics(activeRun?.run_id ?? ''),
      ]);
      setFixes(listRes.fixes);
      setMetrics(metRes);
    } catch (err) {
      onError(err instanceof Error ? err.message : 'Failed to load auto-fix data');
    }
  }

  useEffect(() => {
    void refresh();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [activeRun?.run_id, sevFilter, langFilter, statusFilter, riskFilter]);

  const languages = useMemo(() => {
    const set = new Set<string>(['python', 'javascript', 'typescript', 'yaml', 'json']);
    fixes.forEach((f) => set.add(f.language));
    return ['ALL', ...Array.from(set).sort()];
  }, [fixes]);

  async function handleGenerateAll(findingId?: string) {
    if (!activeRun) return;
    setBusyId(findingId ?? '__ALL__');
    try {
      const res = await api.generateFixes({
        run_id: activeRun.run_id,
        finding_id: findingId,
        workspace_path: wsInput.trim() || '.',
        model_provider: modelProvider,
      });
      onNotice(`Generated ${res.fixes.length} fix proposal(s)${res.errors.length ? `, ${res.errors.length} error(s)` : ''}.`);
      await refresh();
    } catch (err) {
      onError(err instanceof Error ? err.message : 'Fix generation failed');
    } finally {
      setBusyId(null);
    }
  }

  async function handleValidate(fixId: string) {
    setBusyId(fixId);
    try {
      const res = await api.validateFix(fixId, wsInput.trim() || '.');
      onNotice(`Validation ${res.status} for ${fixId} (${res.validation_ms} ms).`);
      await refresh();
      if (preview?.proposal.fix_id === fixId) {
        setPreview(await api.previewFix(fixId));
      }
    } catch (err) {
      onError(err instanceof Error ? err.message : 'Validation failed');
    } finally {
      setBusyId(null);
    }
  }

  async function handlePreview(fixId: string) {
    setBusyId(fixId);
    try {
      setPreview(await api.previewFix(fixId));
    } catch (err) {
      onError(err instanceof Error ? err.message : 'Preview failed');
    } finally {
      setBusyId(null);
    }
  }

  async function handleApply(fixId: string) {
    const ok = window.confirm(
      'Apply this validated patch directly to the local workspace? PR Sentinel will NOT commit, merge, or push automatically.'
    );
    if (!ok) return;
    setBusyId(fixId);
    try {
      const res = await api.applyAutofix(fixId, wsInput.trim() || '.', true);
      onNotice(`Applied ${res.fix_id} to ${res.affected_files.join(', ')} (no auto-commit/push).`);
      await refresh();
      if (preview?.proposal.fix_id === fixId) {
        setPreview(await api.previewFix(fixId));
      }
    } catch (err) {
      onError(err instanceof Error ? err.message : 'Apply failed');
    } finally {
      setBusyId(null);
    }
  }

  async function handleReject(fixId: string) {
    setBusyId(fixId);
    try {
      await api.rejectFix(fixId, 'Rejected via dashboard');
      onNotice(`Rejected ${fixId}.`);
      await refresh();
      if (preview?.proposal.fix_id === fixId) {
        setPreview(await api.previewFix(fixId));
      }
    } catch (err) {
      onError(err instanceof Error ? err.message : 'Reject failed');
    } finally {
      setBusyId(null);
    }
  }

  async function handleRegenerate(fixId: string) {
    setBusyId(fixId);
    try {
      const prop = await api.regenerateFix(fixId, wsInput.trim() || '.', regenFeedback, modelProvider);
      onNotice(`Regenerated ${prop.fix_id} (attempt ${prop.attempt}).`);
      setRegenFeedback('');
      await refresh();
      setPreview(await api.previewFix(prop.fix_id));
    } catch (err) {
      onError(err instanceof Error ? err.message : 'Regenerate failed');
    } finally {
      setBusyId(null);
    }
  }

  return (
    <div className="space-y-4">
      <div className="grid gap-3 sm:grid-cols-4 lg:grid-cols-7">
        {[
          ['Issues Detected', metrics?.issues_detected ?? 0],
          ['Fixes Generated', metrics?.fixes_generated ?? 0],
          ['Validated', metrics?.fixes_validated ?? 0],
          ['Applied', metrics?.fixes_applied ?? 0],
          ['Failed Validations', metrics?.failed_validations ?? 0],
          ['Success Rate', `${metrics?.success_rate_pct ?? 0}%`],
          ['Avg Val Time', `${metrics?.avg_validation_ms ?? 0} ms`],
        ].map(([label, val]) => (
          <div key={String(label)} className="rounded-lg border border-slate-800 bg-slate-900/70 p-3">
            <div className="text-[11px] uppercase tracking-wide text-slate-400">{label}</div>
            <div className="mt-1 font-mono text-lg font-semibold text-white">{val}</div>
          </div>
        ))}
      </div>

      <section className="rounded-lg border border-slate-800 bg-slate-900/70 p-4">
        <div className="flex flex-wrap items-end justify-between gap-3">
          <div className="flex flex-wrap items-end gap-2">
            <label className="text-xs text-slate-300">
              Workspace Path
              <input
                value={wsInput}
                onChange={(e) => setWsInput(e.target.value)}
                className="mt-1 block w-64 rounded border border-slate-700 bg-slate-950 px-2 py-1.5 font-mono text-xs text-white"
              />
            </label>
            <button
              type="button"
              disabled={!activeRun || busyId !== null}
              onClick={() => void handleGenerateAll()}
              className="inline-flex items-center gap-1.5 rounded bg-cyan-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-cyan-500 disabled:opacity-50"
            >
              <Play className="h-3.5 w-3.5" />
              {busyId === '__ALL__' ? 'Generating…' : 'Generate Fixes for Run'}
            </button>
          </div>
          <div className="flex flex-wrap gap-2 text-xs">
            <select value={sevFilter} onChange={(e) => setSevFilter(e.target.value)} className="rounded border border-slate-700 bg-slate-950 px-2 py-1 text-slate-200">
              {['ALL', 'critical', 'high', 'medium', 'low', 'info'].map((s) => <option key={s} value={s}>Sev: {s}</option>)}
            </select>
            <select value={langFilter} onChange={(e) => setLangFilter(e.target.value)} className="rounded border border-slate-700 bg-slate-950 px-2 py-1 text-slate-200">
              {languages.map((l) => <option key={l} value={l}>Lang: {l}</option>)}
            </select>
            <select value={statusFilter} onChange={(e) => setStatusFilter(e.target.value)} className="rounded border border-slate-700 bg-slate-950 px-2 py-1 text-slate-200">
              {['ALL', 'GENERATED', 'VALIDATED', 'VALIDATION_FAILED', 'APPLIED', 'REJECTED'].map((s) => <option key={s} value={s}>Status: {s}</option>)}
            </select>
            <select value={riskFilter} onChange={(e) => setRiskFilter(e.target.value)} className="rounded border border-slate-700 bg-slate-950 px-2 py-1 text-slate-200">
              {['ALL', 'low', 'medium', 'high', 'critical'].map((r) => <option key={r} value={r}>Risk: {r}</option>)}
            </select>
          </div>
        </div>
        {metrics && (
          <p className="mt-2 font-mono text-[11px] text-slate-400">
            Tokens: {metrics.total_tokens_in} in / {metrics.total_tokens_out} out · Est. cost: ${metrics.total_estimated_cost_usd.toFixed(4)} · Cache hits: {metrics.cache_hits} · Explicit approval required (never auto-commits or pushes).
          </p>
        )}
      </section>

      <div className="space-y-3">
        {fixes.length === 0 ? (
          <div className="rounded-lg border border-slate-800 bg-slate-900/50 p-6 text-center text-xs text-slate-400">
            {activeRun ? 'No fix proposals yet. Click "Generate Fixes for Run" above.' : 'Run or select a review first to generate auto-fixes.'}
          </div>
        ) : (
          fixes.map((fix) => (
            <div key={fix.fix_id} className="rounded-lg border border-slate-800 bg-slate-900/70 p-4">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div>
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="font-mono text-xs text-cyan-300">{fix.fix_id}</span>
                    <span className={`rounded border px-1.5 py-0.5 text-[10px] font-medium ${STATUS_BADGE[fix.status] ?? ''}`}>{fix.status}</span>
                    <span className={`rounded border px-1.5 py-0.5 text-[10px] font-medium ${RISK_BADGE[fix.risk_level] ?? ''}`}>risk: {fix.risk_level}</span>
                    <span className="rounded border border-slate-700 bg-slate-800 px-1.5 py-0.5 text-[10px] text-slate-300">{fix.language}</span>
                    {fix.cache_hit && <span className="rounded border border-slate-700 bg-slate-800 px-1.5 py-0.5 text-[10px] text-cyan-200">cache hit</span>}
                  </div>
                  <h3 className="mt-1 text-sm font-semibold text-white">{fix.finding_title || fix.finding_id}</h3>
                  <p className="text-xs text-slate-400">{fix.affected_files.join(', ')} · attempt #{fix.attempt} · {fix.provider_id}/{fix.model_name}</p>
                </div>
                <div className="flex flex-wrap gap-1.5">
                  <button type="button" disabled={busyId !== null} onClick={() => void handleValidate(fix.fix_id)} className="inline-flex items-center gap-1 rounded border border-emerald-500/40 px-2 py-1 text-xs text-emerald-200 hover:bg-emerald-500/10">
                    <ShieldCheck className="h-3.5 w-3.5" /> Validate Fix
                  </button>
                  <button type="button" disabled={busyId !== null} onClick={() => void handlePreview(fix.fix_id)} className="inline-flex items-center gap-1 rounded border border-slate-700 px-2 py-1 text-xs text-slate-200 hover:border-cyan-400">
                    <Eye className="h-3.5 w-3.5" /> Preview Diff
                  </button>
                  <button type="button" disabled={busyId !== null || fix.status !== 'VALIDATED'} onClick={() => void handleApply(fix.fix_id)} className="inline-flex items-center gap-1 rounded bg-emerald-600 px-2 py-1 text-xs font-medium text-white hover:bg-emerald-500 disabled:opacity-40">
                    <Check className="h-3.5 w-3.5" /> Apply Fix
                  </button>
                  <button type="button" disabled={busyId !== null} onClick={() => void handleRegenerate(fix.fix_id)} className="inline-flex items-center gap-1 rounded border border-cyan-500/40 px-2 py-1 text-xs text-cyan-200 hover:bg-cyan-500/10">
                    <RefreshCw className="h-3.5 w-3.5" /> Regenerate
                  </button>
                  <button type="button" disabled={busyId !== null || fix.status === 'APPLIED'} onClick={() => void handleReject(fix.fix_id)} className="inline-flex items-center gap-1 rounded border border-rose-500/40 px-2 py-1 text-xs text-rose-200 hover:bg-rose-500/10 disabled:opacity-40">
                    <X className="h-3.5 w-3.5" /> Reject
                  </button>
                </div>
              </div>
              <p className="mt-2 text-xs text-slate-300"><strong className="text-slate-200">Root cause:</strong> {fix.root_cause}</p>
              {fix.quality && (
                <div className="mt-2 flex flex-wrap gap-3 font-mono text-[11px] text-slate-300">
                  <span>Correctness: {fix.quality.correctness}</span>
                  <span>Tests: {fix.quality.test_impact}</span>
                  <span>Security: {fix.quality.security_impact}</span>
                  <span>Complexity: {fix.quality.complexity_score}</span>
                  <span className="text-amber-200">Confidence (uncalibrated): {fix.quality.confidence_score}/100</span>
                </div>
              )}
              {fix.error_detail && (
                <pre className="mt-2 max-h-28 overflow-auto rounded border border-rose-500/30 bg-rose-950/30 p-2 font-mono text-[11px] text-rose-200">
                  {fix.error_detail}
                </pre>
              )}
            </div>
          ))
        )}
      </div>

      {preview && (
        <section className="rounded-lg border border-cyan-500/40 bg-slate-900 p-4">
          <div className="mb-3 flex items-center justify-between">
            <h2 className="text-sm font-semibold text-white">Diff Preview &amp; Audit — {preview.proposal.fix_id}</h2>
            <button type="button" onClick={() => setPreview(null)} className="text-xs text-slate-400 hover:text-white">Close</button>
          </div>
          {preview.proposal.side_by_side.map((s) => (
            <div key={s.file_path} className="mb-3">
              <div className="mb-1 font-mono text-xs text-slate-300">{s.file_path} (+{s.lines_added} / -{s.lines_deleted})</div>
              <div className="grid gap-2 md:grid-cols-2">
                <div>
                  <div className="mb-1 text-[10px] uppercase text-rose-300">Original</div>
                  <pre className="max-h-64 overflow-auto rounded border border-slate-800 bg-slate-950 p-2 font-mono text-[11px] text-slate-200">{s.original_code}</pre>
                </div>
                <div>
                  <div className="mb-1 text-[10px] uppercase text-emerald-300">Updated</div>
                  <pre className="max-h-64 overflow-auto rounded border border-slate-800 bg-slate-950 p-2 font-mono text-[11px] text-slate-200">{s.updated_code}</pre>
                </div>
              </div>
            </div>
          ))}
          {preview.proposal.validation_steps.length > 0 && (
            <div className="mb-3 flex flex-wrap gap-2 text-[11px]">
              {preview.proposal.validation_steps.map((st) => (
                <span key={st.step} className={`rounded border px-2 py-0.5 font-mono ${st.status === 'PASSED' ? 'border-emerald-500/40 text-emerald-200' : st.status === 'FAILED' ? 'border-rose-500/40 text-rose-200' : 'border-slate-700 text-slate-300'}`}>
                  {st.step}: {st.status}
                </span>
              ))}
            </div>
          )}
          <div className="mb-3 flex gap-2">
            <input
              value={regenFeedback}
              onChange={(e) => setRegenFeedback(e.target.value)}
              placeholder="Optional feedback for Regenerate Fix…"
              className="flex-1 rounded border border-slate-700 bg-slate-950 px-2 py-1 text-xs text-white"
            />
            <button type="button" onClick={() => void handleRegenerate(preview.proposal.fix_id)} className="rounded bg-cyan-600 px-3 py-1 text-xs text-white hover:bg-cyan-500">
              Regenerate with Feedback
            </button>
          </div>
          {preview.proposal.quality && (
            <p className="mb-2 text-[11px] text-amber-200/90">{preview.proposal.quality.disclaimer}</p>
          )}
          <div className="text-[11px] text-slate-400">
            <strong className="text-slate-300">Audit Trail:</strong>
            <ul className="mt-1 space-y-0.5 font-mono">
              {preview.audit.map((a) => (
                <li key={a.audit_id}>{a.created_at} · {a.action} · {a.actor} · {a.status} {a.detail ? `(${a.detail})` : ''}</li>
              ))}
            </ul>
          </div>
        </section>
      )}
    </div>
  );
}
