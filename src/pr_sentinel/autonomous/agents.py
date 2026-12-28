"""Specialized autonomous AI agents, model routing, and bounded-parallel CoordinatorAgent."""

from __future__ import annotations

import ast
import heapq
import random
import re
import threading
import time
import uuid
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FuturesTimeoutError
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

from pr_sentinel.autofix.engine import AutoFixEngine
from pr_sentinel.autonomous.indexer import RepositoryIntelligenceEngine, extract_manifest_changes
from pr_sentinel.autonomous.models import (
    AgentEventLog,
    AgentRole,
    AgentTaskRecord,
    AutonomousWorkflowResult,
    ChangeImpactReport,
    RepoEvent,
    RepoEventType,
)
from pr_sentinel.autonomous.prioritization import PrioritizationEngine
from pr_sentinel.autonomous.recommendations import RecommendationEngine
from pr_sentinel.autonomous.regression import RegressionDetector
from pr_sentinel.config import AutoFixConfig, AutonomousConfig, LimitsConfig, ReviewPolicyConfig
from pr_sentinel.core.dedup import deduplicate_findings
from pr_sentinel.core.engine import ReviewEngine
from pr_sentinel.core.models import (
    FindingCategory,
    NormalizedDiff,
    ProvenanceLabel,
    ReviewFinding,
    ReviewResult,
    Severity,
    VerificationState,
    utc_now_iso,
)
from pr_sentinel.core.redaction import redact_secrets
from pr_sentinel.errors import (
    AutonomousError,
    ModelTimeoutError,
    ModelUnavailableError,
    ProviderRateLimitError,
    SecurityPolicyError,
)
from pr_sentinel.providers.llm.base import ModelProvider
from pr_sentinel.security.prompt_guard import detect_prompt_injection_signals, neutralize_delimiters
from pr_sentinel.storage.sqlite_store import SQLiteCheckpointStore

_SECRET_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("aws_access_key", re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b")),
    ("github_token", re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{22,})\b")),
    ("gitlab_token", re.compile(r"\bglpat-[A-Za-z0-9_\-]{16,}\b")),
    ("private_key", re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----")),
    ("api_key_literal", re.compile(r"\bsk-[A-Za-z0-9_\-]{20,}\b")),
)
_FORBIDDEN_CORE_IMPORTS = (
    "fastapi",
    "uvicorn",
    "httpx",
    "requests",
    "github",
    "gitlab",
    "atlassian",
    "openai",
    "anthropic",
    "ollama",
    "sqlite3",
)


@dataclass
class RepoContextBundle:
    """Shared read-only context built once per workflow so agents never re-index the repo."""

    workflow_id: str
    event: RepoEvent
    diff: NormalizedDiff
    workspace: Path | None
    impact: ChangeImpactReport
    context_summary: dict[str, Any]
    shared_findings: list[ReviewFinding] = field(default_factory=list)
    findings_lock: threading.Lock = field(default_factory=threading.Lock)
    injection_signals: int = 0
    review_run_id: str = ""
    complexity_hotspots: list[dict[str, Any]] = field(default_factory=list)
    boundary_violations: list[str] = field(default_factory=list)
    candidate_fix_ids: list[str] = field(default_factory=list)
    test_suggestions: list[dict[str, Any]] = field(default_factory=list)
    cancel_event: threading.Event = field(default_factory=threading.Event)

    def add_findings(self, items: list[ReviewFinding]) -> None:
        if not items:
            return
        with self.findings_lock:
            self.shared_findings.extend(items)


class ModelRouter:
    """Routes tasks to fast or reasoning providers based on complexity with cost accounting."""

    def __init__(
        self,
        *,
        fast_provider: ModelProvider,
        reasoning_provider: ModelProvider,
        config: AutonomousConfig,
        offline: bool = True,
    ) -> None:
        self.fast_provider = fast_provider
        self.reasoning_provider = reasoning_provider
        self.config = config
        self.offline = offline

    def select(self, complexity: str) -> tuple[ModelProvider, float, float]:
        if complexity == "reasoning":
            prov = self.reasoning_provider
            in_cost = self.config.cost_reasoning_in_per_1k
            out_cost = self.config.cost_reasoning_out_per_1k
        else:
            prov = self.fast_provider
            in_cost = self.config.cost_fast_in_per_1k
            out_cost = self.config.cost_fast_out_per_1k
        if self.offline and prov.is_external_egress:
            raise SecurityPolicyError(
                f"offline mode forbids external model provider {prov.provider_id!r} for autonomous agent"
            )
        return prov, in_cost, out_cost

    def estimate_cost(self, tokens_in: int, tokens_out: int, complexity: str) -> float:
        _, in_c, out_c = self.select(complexity)
        return round((tokens_in / 1000.0) * in_c + (tokens_out / 1000.0) * out_c, 6)


def _sec_finding(
    file_path: str,
    line_no: int,
    title: str,
    snippet: str,
    *,
    category: FindingCategory = "security",
    severity: Severity = "high",
    cwe_id: str | None = None,
    tool: str = "autonomous-security",
    provenance: ProvenanceLabel = ProvenanceLabel.CONFIRMED_SCANNER_FINDING,
    remediation: str = "",
) -> ReviewFinding:
    return ReviewFinding(
        finding_id="sec-" + uuid.uuid4().hex[:10],
        category=category,
        title=title[:140],
        description=f"[{tool}] {title}",
        file_path=file_path,
        line_start=max(1, line_no),
        line_end=max(1, line_no),
        evidence_snippet=redact_secrets(snippet)[:200],
        why_it_matters="Flagged by automated security/architecture inspection.",
        severity=severity,
        confidence_label="high" if provenance == ProvenanceLabel.CONFIRMED_SCANNER_FINDING else "medium",
        confidence_basis="deterministic_rule",
        suggested_remediation=remediation,
        provenance=provenance,
        verification_state=(
            VerificationState.SCANNER_VERIFIED
            if provenance == ProvenanceLabel.CONFIRMED_SCANNER_FINDING
            else VerificationState.MANUAL_CHECK_NEEDED
        ),
        source_tools=[tool],
        cwe_id=cwe_id,
    )


class ReviewAgent:
    """Reuses the existing 18-step ReviewEngine with shared context and fast/reasoning routing."""

    role = AgentRole.REVIEW

    def __init__(
        self,
        *,
        router: ModelRouter,
        store: SQLiteCheckpointStore,
        limits: LimitsConfig,
        policy: ReviewPolicyConfig,
    ) -> None:
        self.router = router
        self.store = store
        self.limits = limits
        self.policy = policy

    def run(self, ctx: RepoContextBundle) -> tuple[dict[str, Any], int, int, float, str, str]:
        changed_lines = sum(f.total_changed_lines for f in ctx.diff.files)
        complexity = "reasoning" if (len(ctx.diff.files) >= 6 or changed_lines >= 200) else "fast"
        provider, _, _ = self.router.select(complexity)
        engine = ReviewEngine(
            model_provider=provider,
            limits=self.limits,
            policy=self.policy,
            checkpoint_store=self.store,
            offline=self.router.offline,
        )
        res: ReviewResult = engine.review(ctx.diff, workspace=ctx.workspace)
        ctx.review_run_id = res.run_id
        ctx.add_findings(list(res.findings))
        t_in = res.metrics.tokens_in
        t_out = res.metrics.tokens_out
        cost = self.router.estimate_cost(t_in, t_out, complexity)
        summary = {
            "review_run_id": res.run_id,
            "findings_count": len(res.findings),
            "routing": complexity,
            "status": res.status,
            "partial": res.partial,
        }
        return summary, t_in, t_out, cost, provider.provider_id, provider.model_name


class SecurityAgent:
    """Detects exposed secrets, unsafe dependency manifest changes, and CI workflow modifications."""

    role = AgentRole.SECURITY

    def __init__(self, *, router: ModelRouter) -> None:
        self.router = router

    def run(self, ctx: RepoContextBundle) -> tuple[dict[str, Any], int, int, float, str, str]:
        provider, _, _ = self.router.select("fast")
        found: list[ReviewFinding] = []
        inj_count = 0
        for fd in ctx.diff.files:
            # Prompt-injection telemetry (neutralized before any LLM prompt)
            for h in fd.hunks:
                for ln in h.lines:
                    if ln.kind != "add":
                        continue
                    inj_count += len(detect_prompt_injection_signals(ln.content))
                    safe_line = neutralize_delimiters(ln.content)
                    for label, pat in _SECRET_PATTERNS:
                        if pat.search(safe_line):
                            found.append(
                                _sec_finding(
                                    fd.file_path,
                                    ln.new_line or 1,
                                    f"Potential exposed credential ({label})",
                                    "[REDACTED SECRET MATCH]",
                                    category="secret",
                                    severity="critical",
                                    cwe_id="CWE-798",
                                    remediation="Remove the credential, rotate it immediately, and load it from env/secret store.",
                                )
                            )
            if fd.file_path.startswith(".github/workflows/"):
                found.append(
                    _sec_finding(
                        fd.file_path,
                        1,
                        "CI workflow modified — requires security review",
                        fd.file_path,
                        category="configuration",
                        severity="medium",
                        provenance=ProvenanceLabel.REQUIRES_MANUAL_VERIFICATION,
                        remediation="Verify least-privilege permissions, pinned action SHAs, and untrusted-PR triggers.",
                    )
                )
        for manifest in ctx.impact.changed_dependencies:
            found.append(
                _sec_finding(
                    manifest,
                    1,
                    f"Dependency manifest changed: {manifest}",
                    manifest,
                    category="dependency",
                    severity="medium",
                    provenance=ProvenanceLabel.REQUIRES_MANUAL_VERIFICATION,
                    remediation="Audit added/upgraded packages against OSV/advisory databases.",
                )
            )
        ctx.injection_signals += inj_count
        ctx.add_findings(found)
        return (
            {"security_findings": len(found), "injection_signals": inj_count},
            0,
            0,
            0.0,
            provider.provider_id,
            provider.model_name,
        )


class TestingAgent:
    """Identifies missing test coverage and synthesizes concrete pytest/unit test skeletons."""

    role = AgentRole.TESTING

    def __init__(self, *, router: ModelRouter, store: SQLiteCheckpointStore) -> None:
        self.router = router
        self.store = store

    def run(self, ctx: RepoContextBundle) -> tuple[dict[str, Any], int, int, float, str, str]:
        provider, _, _ = self.router.select("fast")
        suggestions: list[dict[str, Any]] = []
        findings: list[ReviewFinding] = []
        for rel in ctx.impact.files_missing_tests[:10]:
            syms = self.store.load_repo_symbols(ctx.event.repo_id, rel)
            targets = [s.name for s in syms if s.kind in ("function", "async_function", "class") and not s.name.startswith("_")][:5]
            if targets:
                stem = Path(rel).stem
                lines = [f"def test_{stem}_{name}():\n    # TODO: verify normal, boundary, and error cases for {name}\n    assert True" for name in targets]
                skeleton = "\n\n".join(lines)
            else:
                skeleton = f"def test_{Path(rel).stem}_smoke():\n    # TODO: add coverage for changed lines\n    assert True"
            suggestions.append({"file_path": rel, "symbols": targets, "proposed_test_skeleton": skeleton})
            findings.append(
                _sec_finding(
                    rel,
                    1,
                    f"Missing unit tests for modified module {rel}",
                    f"Untested symbols: {', '.join(targets) or rel}",
                    category="missing_tests",
                    severity="medium",
                    tool="autonomous-testing",
                    provenance=ProvenanceLabel.AI_SUGGESTED_FINDING,
                    remediation=f"Add targeted unit tests covering {', '.join(targets) or rel}.",
                )
            )
        ctx.test_suggestions.extend(suggestions)
        ctx.add_findings(findings)
        return (
            {"files_missing_tests": len(ctx.impact.files_missing_tests), "test_skeletons": len(suggestions)},
            0,
            0,
            0.0,
            provider.provider_id,
            provider.model_name,
        )


class ArchitectureAgent:
    """Evaluates dependency cycles, high coupling, complexity hotspots, and core layer boundaries."""

    role = AgentRole.ARCHITECTURE

    def __init__(self, *, router: ModelRouter, store: SQLiteCheckpointStore) -> None:
        self.router = router
        self.store = store

    def run(self, ctx: RepoContextBundle) -> tuple[dict[str, Any], int, int, float, str, str]:
        provider, _, _ = self.router.select("reasoning")
        violations: list[str] = []
        hotspots: list[dict[str, Any]] = []
        findings: list[ReviewFinding] = []

        # Complexity hotspots on changed files from indexed symbols
        for rel in ctx.impact.changed_files:
            for sym in self.store.load_repo_symbols(ctx.event.repo_id, rel):
                if sym.complexity >= 10:
                    hotspots.append(
                        {
                            "file_path": rel,
                            "name": sym.name,
                            "line_start": sym.line_start,
                            "complexity": sym.complexity,
                        }
                    )
            # Check hexagonal core boundary violations using Python AST (safe, no exec)
            if "/core/" in rel and rel.endswith(".py") and ctx.workspace is not None:
                abs_p = (ctx.workspace / rel).resolve()
                try:
                    abs_p.relative_to(ctx.workspace.resolve())
                    if abs_p.is_file():
                        tree = ast.parse(abs_p.read_text(encoding="utf-8", errors="replace"), filename=rel)
                        for node in ast.walk(tree):
                            mod = ""
                            if isinstance(node, ast.Import):
                                for alias in node.names:
                                    mod = alias.name
                                    if mod.split(".", 1)[0] in _FORBIDDEN_CORE_IMPORTS:
                                        msg = f"{rel}:{node.lineno} imports forbidden adapter/infra module '{mod}'"
                                        violations.append(msg)
                            elif isinstance(node, ast.ImportFrom) and node.module:
                                mod = node.module
                                if mod.split(".", 1)[0] in _FORBIDDEN_CORE_IMPORTS or mod.startswith("pr_sentinel.server"):
                                    msg = f"{rel}:{node.lineno} imports forbidden adapter/infra module '{mod}'"
                                    violations.append(msg)
                except (OSError, ValueError, SyntaxError):
                    pass

        for cyc in ctx.impact.dependency_cycles[:4]:
            findings.append(
                _sec_finding(
                    cyc[0],
                    1,
                    "Circular module dependency detected",
                    " -> ".join(cyc),
                    category="maintainability",
                    severity="medium",
                    tool="autonomous-architecture",
                    provenance=ProvenanceLabel.CONFIRMED_SCANNER_FINDING,
                    remediation="Break import cycle by extracting shared types into a leaf module.",
                )
            )
        for v in violations[:6]:
            findings.append(
                _sec_finding(
                    v.split(":", 1)[0],
                    1,
                    "Hexagonal core boundary violation",
                    v,
                    category="maintainability",
                    severity="high",
                    tool="autonomous-architecture",
                    provenance=ProvenanceLabel.CONFIRMED_SCANNER_FINDING,
                    remediation="Move external SDK/framework imports behind a Protocol adapter outside core/.",
                )
            )

        ctx.complexity_hotspots.extend(sorted(hotspots, key=lambda h: int(h["complexity"]), reverse=True))
        ctx.boundary_violations.extend(violations)
        ctx.add_findings(findings)
        return (
            {
                "dependency_cycles": len(ctx.impact.dependency_cycles),
                "high_coupling_modules": len(ctx.impact.high_coupling_modules),
                "complexity_hotspots": len(hotspots),
                "boundary_violations": len(violations),
            },
            0,
            0,
            0.0,
            provider.provider_id,
            provider.model_name,
        )


class FixAgent:
    """Generates candidate patches via the existing AutoFixEngine (never auto-applies or pushes)."""

    role = AgentRole.FIX

    def __init__(
        self,
        *,
        router: ModelRouter,
        store: SQLiteCheckpointStore,
        autofix_config: AutoFixConfig,
    ) -> None:
        self.router = router
        self.store = store
        self.autofix_config = autofix_config

    def run(self, ctx: RepoContextBundle) -> tuple[dict[str, Any], int, int, float, str, str]:
        provider, _, _ = self.router.select("fast")
        if not self.autofix_config.enabled or ctx.workspace is None or not ctx.review_run_id:
            return {"generated_fixes": 0, "skipped": True}, 0, 0, 0.0, provider.provider_id, provider.model_name

        # Only propose fixes for eligible code/security findings on real files contained in workspace.
        ws = ctx.workspace
        ws_root = ws.resolve()
        eligible: list[ReviewFinding] = []
        for f in ctx.shared_findings:
            if f.category not in ("security", "runtime_bug", "error_handling", "type_null", "configuration"):
                continue
            try:
                cand = (ws_root / f.file_path).resolve()
                cand.relative_to(ws_root)
            except (OSError, ValueError):
                continue
            if cand.is_file():
                eligible.append(f)
            if len(eligible) >= 4:
                break
        if not eligible:
            return {"generated_fixes": 0}, 0, 0, 0.0, provider.provider_id, provider.model_name

        eng = AutoFixEngine(
            model_provider=provider,
            store=self.store,
            config=self.autofix_config,
            offline=self.router.offline,
        )
        props, errs = eng.generate_fixes_concurrent(
            ctx.review_run_id, eligible, ws, max_concurrency=min(2, self.autofix_config.max_concurrency)
        )
        ctx.candidate_fix_ids.extend(p.fix_id for p in props)
        t_in = sum(p.tokens_in for p in props)
        t_out = sum(p.tokens_out for p in props)
        cost = sum(p.estimated_cost_usd for p in props)
        return (
            {"generated_fixes": len(props), "errors": len(errs), "fix_ids": [p.fix_id for p in props]},
            t_in,
            t_out,
            round(cost, 6),
            provider.provider_id,
            provider.model_name,
        )


class CoordinatorAgent:
    """Priority-queued, bounded-parallel multi-agent orchestrator sharing one RepoContextBundle."""

    def __init__(
        self,
        *,
        store: SQLiteCheckpointStore,
        fast_provider: ModelProvider,
        reasoning_provider: ModelProvider | None = None,
        autonomous_config: AutonomousConfig | None = None,
        limits: LimitsConfig | None = None,
        policy: ReviewPolicyConfig | None = None,
        autofix_config: AutoFixConfig | None = None,
        offline: bool = True,
    ) -> None:
        self.store = store
        self.config = autonomous_config or AutonomousConfig()
        self.limits = limits or LimitsConfig()
        self.policy = policy or ReviewPolicyConfig()
        self.autofix_config = autofix_config or AutoFixConfig()
        self.router = ModelRouter(
            fast_provider=fast_provider,
            reasoning_provider=reasoning_provider or fast_provider,
            config=self.config,
            offline=offline,
        )
        self.indexer = RepositoryIntelligenceEngine(
            store,
            max_files=self.config.max_index_files,
            max_file_bytes=self.config.max_index_file_bytes,
        )
        self.prioritizer = PrioritizationEngine(self.config)
        self.regression = RegressionDetector(store)
        self.recommender = RecommendationEngine(store)

    def _log(
        self,
        logs: list[AgentEventLog],
        workflow_id: str,
        role: AgentRole,
        level: Literal["INFO", "WARNING", "ERROR"],
        message: str,
        metadata: dict[str, Any] | None = None,
    ) -> None:
        entry = AgentEventLog(
            log_id="log-" + uuid.uuid4().hex[:12],
            workflow_id=workflow_id,
            agent_role=role,
            level=level,
            message=redact_secrets(message)[:500],
            metadata=metadata or {},
        )
        logs.append(entry)
        self.store.record_agent_event(entry)

    def _run_with_retry(
        self,
        task: AgentTaskRecord,
        fn: Callable[[RepoContextBundle], tuple[dict[str, Any], int, int, float, str, str]],
        ctx: RepoContextBundle,
        logs: list[AgentEventLog],
    ) -> AgentTaskRecord:
        if ctx.cancel_event.is_set():
            task.status = "CANCELLED"
            return task

        task.status = "RUNNING"
        task.started_at = utc_now_iso()
        t0 = time.monotonic()
        attempts_allowed = 1 + max(0, self.config.max_retries)
        last_err = ""
        for attempt in range(1, attempts_allowed + 1):
            if ctx.cancel_event.is_set():
                task.status = "CANCELLED"
                break
            task.attempts = attempt
            try:
                summary, t_in, t_out, cost, prov_id, model_name = fn(ctx)
                task.status = "SUCCEEDED"
                task.summary = summary
                task.tokens_in = t_in
                task.tokens_out = t_out
                task.estimated_cost_usd = cost
                task.model_provider = prov_id
                task.model_name = model_name
                task.error_detail = ""
                break
            except (ModelTimeoutError, ModelUnavailableError, ProviderRateLimitError) as exc:
                last_err = redact_secrets(str(exc))
                self._log(logs, ctx.workflow_id, task.agent_role, "WARNING", f"Transient failure attempt {attempt}: {last_err}")
                if attempt < attempts_allowed:
                    delay = min(4.0, 0.25 * (2 ** (attempt - 1))) + random.uniform(0.0, 0.08)  # noqa: S311
                    time.sleep(delay)
            except Exception as exc:
                last_err = redact_secrets(str(exc))
                self._log(logs, ctx.workflow_id, task.agent_role, "ERROR", f"Agent failed: {last_err}")
                break
        if task.status == "RUNNING":
            task.status = "FAILED"
            task.error_detail = last_err[:500]
        task.duration_ms = max(1, int((time.monotonic() - t0) * 1000))
        task.finished_at = utc_now_iso()
        return task

    def execute_workflow(
        self,
        *,
        event: RepoEvent,
        diff: NormalizedDiff,
        workspace: Path | None = None,
        generate_fixes: bool = True,
        run_regression_tests: bool = False,
        test_command: list[str] | None = None,
        cancel_event: threading.Event | None = None,
    ) -> AutonomousWorkflowResult:
        """Run the full 10-step autonomous workflow and persist complete observability telemetry."""
        if not self.config.enabled:
            raise AutonomousError("Autonomous Repository Intelligence is disabled by configuration")

        t_wf = time.monotonic()
        workflow_id = "wf-" + uuid.uuid4().hex[:12]
        logs: list[AgentEventLog] = []
        started_at = utc_now_iso()
        cancel = cancel_event or threading.Event()

        # Persist initial workflow row so FK constraints on agent_events/agent_tasks pass.
        initial = AutonomousWorkflowResult(
            workflow_id=workflow_id,
            event_id=event.event_id,
            repo_id=event.repo_id,
            event_type=event.event_type,
            pr_number=event.pr_number,
            base_sha=event.before_sha or diff.change.base_sha,
            head_sha=event.after_sha or diff.change.head_sha,
            status="COMPLETED",
            started_at=started_at,
        )
        self.store.save_agent_run(initial)
        self._log(logs, workflow_id, AgentRole.COORDINATOR, "INFO", f"Started workflow for {event.event_type.value} on {event.repo_id}")

        # Step 2 & 3: Incremental repo indexing + shared change-impact context
        changed_files = [f.file_path for f in diff.files]
        changed_deps = sorted(set(event.changed_dependencies) | set(extract_manifest_changes(changed_files)))
        if workspace is not None and workspace.is_dir():
            self.indexer.index_repository(event.repo_id, workspace)
        impact = self.indexer.analyze_change_impact(event.repo_id, changed_files, changed_dependencies=changed_deps)
        ctx_summary = self.indexer.dump_context_summary(event.repo_id, changed_files)

        ctx = RepoContextBundle(
            workflow_id=workflow_id,
            event=event,
            diff=diff,
            workspace=workspace,
            impact=impact,
            context_summary=ctx_summary,
            cancel_event=cancel,
        )

        # Step 4 & 5: Priority-queued bounded-parallel specialized agents
        review_agent = ReviewAgent(router=self.router, store=self.store, limits=self.limits, policy=self.policy)
        security_agent = SecurityAgent(router=self.router)
        testing_agent = TestingAgent(router=self.router, store=self.store)
        arch_agent = ArchitectureAgent(router=self.router, store=self.store)
        fix_agent = FixAgent(router=self.router, store=self.store, autofix_config=self.autofix_config)

        heap: list[tuple[int, int, AgentTaskRecord, Callable[[RepoContextBundle], tuple[dict[str, Any], int, int, float, str, str]]]] = []
        seq = 0
        for prio, role, runner in (
            (1, AgentRole.SECURITY, security_agent.run),
            (2, AgentRole.REVIEW, review_agent.run),
            (3, AgentRole.ARCHITECTURE, arch_agent.run),
            (4, AgentRole.TESTING, testing_agent.run),
        ):
            rec = AgentTaskRecord(task_id="tsk-" + uuid.uuid4().hex[:10], workflow_id=workflow_id, agent_role=role, priority=prio)
            heapq.heappush(heap, (prio, seq, rec, runner))
            seq += 1

        tasks: list[AgentTaskRecord] = []
        workers = max(1, min(self.config.max_concurrency, 16))
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futs = []
            while heap:
                _, _, rec, runner = heapq.heappop(heap)
                futs.append((rec, pool.submit(self._run_with_retry, rec, runner, ctx, logs)))
            for rec, fut in futs:
                try:
                    done_task = fut.result(timeout=self.config.task_timeout_s)
                except FuturesTimeoutError:
                    cancel.set()
                    rec.status = "FAILED"
                    rec.error_detail = f"timed out after {self.config.task_timeout_s:.1f}s"
                    rec.finished_at = utc_now_iso()
                    done_task = rec
                    self._log(logs, workflow_id, rec.agent_role, "ERROR", rec.error_detail)
                tasks.append(done_task)
                self.store.save_agent_task(done_task)
                self._log(logs, workflow_id, done_task.agent_role, "INFO", f"Task finished with status={done_task.status}")

        # Step 6: Consolidate & deduplicate findings before fix generation
        deduped, _merged = deduplicate_findings(ctx.shared_findings)
        ctx.shared_findings = deduped

        # Step 8 (optional Fix Agent runs after Review/Security findings are consolidated)
        if generate_fixes and not cancel.is_set():
            fix_rec = AgentTaskRecord(task_id="tsk-" + uuid.uuid4().hex[:10], workflow_id=workflow_id, agent_role=AgentRole.FIX, priority=5)
            fix_done = self._run_with_retry(fix_rec, fix_agent.run, ctx, logs)
            tasks.append(fix_done)
            self.store.save_agent_task(fix_done)
            self._log(logs, workflow_id, AgentRole.FIX, "INFO", f"Fix agent status={fix_done.status}")

        # Step 7: Prioritization & proactive regression detection
        prev_open = set(self.store.load_open_issue_history(event.repo_id))
        prioritized = self.prioritizer.prioritize(
            deduped,
            changed_lines_total=sum(f.total_changed_lines for f in diff.files),
            previous_fingerprints=prev_open,
            regression_files=set(changed_files) if event.event_type in (RepoEventType.PR_SYNCHRONIZE, RepoEventType.PR_FORCE_PUSH, RepoEventType.PUSH) else set(),
        )
        reg_report = self.regression.evaluate(
            repo_id=event.repo_id,
            workflow_id=workflow_id,
            current_sha=event.after_sha or diff.change.head_sha,
            prioritized=prioritized,
            workspace=workspace,
            run_tests=run_regression_tests,
            test_command=test_command,
            previous_sha=event.before_sha or diff.change.base_sha,
        )

        # Generate actionable recommendations
        recs = self.recommender.generate(
            workflow_id=workflow_id,
            repo_id=event.repo_id,
            event=event,
            impact=impact,
            prioritized=prioritized,
            complexity_hotspots=ctx.complexity_hotspots,
            boundary_violations=ctx.boundary_violations,
        )
        for rec in recs:
            self.store.save_recommendation(rec)

        failed_tasks = sum(1 for t in tasks if t.status == "FAILED")
        retries = sum(max(0, t.attempts - 1) for t in tasks)
        status: Any = "CANCELLED" if cancel.is_set() else ("PARTIAL" if failed_tasks and failed_tasks < len(tasks) else ("FAILED" if failed_tasks == len(tasks) and tasks else "COMPLETED"))
        marker = f"<!-- pr-sentinel-autonomous:{event.repo_id}:{event.pr_number or 0}:{(event.after_sha or diff.change.head_sha)[:12]} -->"

        result = AutonomousWorkflowResult(
            workflow_id=workflow_id,
            event_id=event.event_id,
            repo_id=event.repo_id,
            event_type=event.event_type,
            pr_number=event.pr_number,
            base_sha=event.before_sha or diff.change.base_sha,
            head_sha=event.after_sha or diff.change.head_sha,
            status=status,
            review_run_id=ctx.review_run_id,
            impact=impact,
            prioritized_findings=prioritized,
            regression=reg_report,
            recommendations=recs,
            candidate_fix_ids=ctx.candidate_fix_ids,
            tasks=tasks,
            logs=logs,
            injection_signals_count=ctx.injection_signals,
            published_comment=False,
            comment_marker=marker,
            duration_ms=max(1, int((time.monotonic() - t_wf) * 1000)),
            tokens_in=sum(t.tokens_in for t in tasks),
            tokens_out=sum(t.tokens_out for t in tasks),
            estimated_cost_usd=round(sum(t.estimated_cost_usd for t in tasks), 6),
            retry_count=retries,
            failed_tasks=failed_tasks,
            started_at=started_at,
            finished_at=utc_now_iso(),
        )
        self.store.save_agent_run(result)
        return result
