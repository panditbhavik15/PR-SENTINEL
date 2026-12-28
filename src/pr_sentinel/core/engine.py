"""Core provider-independent 18-step PR Sentinel review engine."""

from __future__ import annotations

import hashlib
import json
import logging
import random
import re
import time
import uuid
from pathlib import Path
from typing import Any, Protocol

from jsonschema import Draft202012Validator

from pr_sentinel.agents.base import CancellationToken, ProgressCallback
from pr_sentinel.agents.consensus import apply_consensus, calculate_risk_score, severity_distribution
from pr_sentinel.agents.fixes import generate_fix_proposals
from pr_sentinel.agents.investigation import investigate_findings
from pr_sentinel.agents.memory import MemoryContext, load_memory_context, memory_repo_key, record_run_memory
from pr_sentinel.agents.orchestrator import AgentOrchestrator
from pr_sentinel.agents.regression import analyze_regressions
from pr_sentinel.config import LimitsConfig, PerformanceConfig, ReviewIntelligenceConfig, ReviewPolicyConfig
from pr_sentinel.core.batcher import build_review_batches
from pr_sentinel.core.classifier import classify_file
from pr_sentinel.core.dedup import deduplicate_findings
from pr_sentinel.core.evidence import validate_findings_evidence
from pr_sentinel.core.grouping import group_related_files
from pr_sentinel.core.ledger import FileStatusLedger
from pr_sentinel.core.models import (
    AgentExecutionRecord,
    BatchExecutionRecord,
    FileDiff,
    FileStatus,
    FileStatusEntry,
    FixProposal,
    NormalizedDiff,
    ProvenanceLabel,
    RegressionAnalysis,
    RejectedFinding,
    ResourceMetrics,
    ReviewBatch,
    ReviewFinding,
    ReviewResult,
    RootCauseInvestigation,
    RunStatus,
    VerificationState,
    utc_now_iso,
)
from pr_sentinel.core.ranker import rank_and_filter_findings
from pr_sentinel.core.redaction import redact_secrets, sanitize_outbound_markdown
from pr_sentinel.errors import (
    ModelOutputError,
    ModelTimeoutError,
    ModelUnavailableError,
    ProviderRateLimitError,
    SecurityPolicyError,
)
from pr_sentinel.intelligence.graph import build_contract_digests, build_dependency_graph
from pr_sentinel.intelligence.parser import ParsedFileResult, parse_file_intelligence
from pr_sentinel.performance.cache import ParseResultCache, parse_cache_key
from pr_sentinel.providers.llm.base import ModelProvider
from pr_sentinel.providers.llm.prompts import (
    FINDING_BATCH_SCHEMA,
    PROMPT_VERSION,
    SYSTEM_PROMPT_CROSS_FILE,
    SYSTEM_PROMPT_INDIVIDUAL,
)
from pr_sentinel.security.base import SecurityScannerAdapter
from pr_sentinel.security.prompt_guard import build_isolated_user_payload, sanitize_ai_text
from pr_sentinel.security.runner import run_security_scanners

logger = logging.getLogger("pr_sentinel.engine")
_BATCH_VALIDATOR = Draft202012Validator(FINDING_BATCH_SCHEMA)
_CWE_RE = re.compile(r"^CWE-\d{1,5}$")


class CheckpointStore(Protocol):
    """Minimal persistence contract implemented by SQLiteCheckpointStore (and Postgres in P1)."""

    def init_run(
        self,
        *,
        run_id: str,
        idempotency_key: str,
        provider: str,
        repo_ref: str,
        pr_number: int | None,
        base_sha: str,
        head_sha: str,
        diff_sha256: str,
        model_provider: str,
        model_name: str,
        retention_days: int = 30,
    ) -> None: ...

    def save_file_statuses(self, run_id: str, entries: list[FileStatusEntry]) -> None: ...

    def save_batch_result(
        self,
        run_id: str,
        record: BatchExecutionRecord,
        raw_findings: list[ReviewFinding],
    ) -> None: ...

    def load_completed_batches(self, run_id: str) -> dict[str, tuple[str, list[ReviewFinding]]]: ...

    def save_final_result(self, result: ReviewResult) -> None: ...


def _idempotency_key(diff: NormalizedDiff, model_provider: str, model_name: str, prompt_version: str) -> str:
    raw = (
        f"{diff.change.provider}:{diff.change.repo.repo_id}:{diff.change.number}:"
        f"{diff.change.head_sha}:{diff.diff_sha256}:{model_provider}:{model_name}:{prompt_version}"
    ).encode()
    return hashlib.sha256(raw).hexdigest()[:32]


def _finding_id(batch_id: str, item: dict[str, Any]) -> str:
    raw = (
        f"{batch_id}:{item['file_path']}:{item['line_start']}:{item['category']}:{item['title']}"
    ).encode()
    return "ai-" + hashlib.sha256(raw).hexdigest()[:14]


def _parse_model_findings(
    batch: ReviewBatch,
    parsed_json: dict[str, Any],
) -> tuple[list[ReviewFinding], list[RejectedFinding]]:
    """Validate structured model output strictly against JSON Schema + canonical domain rules."""
    errors = list(_BATCH_VALIDATOR.iter_errors(parsed_json))
    if errors:
        return [], [
            RejectedFinding(
                rejection_id="rej-schema-" + hashlib.sha256(f"{batch.batch_id}:{errors[0].message}".encode()).hexdigest()[:10],
                batch_id=batch.batch_id,
                reason="schema_invalid",
                detail=redact_secrets(errors[0].message)[:300],
            )
        ]

    findings: list[ReviewFinding] = []
    rejected: list[RejectedFinding] = []
    for raw in parsed_json.get("findings", []):
        try:
            line_start = int(raw["line_start"])
            line_end = int(raw["line_end"])
            if line_end < line_start:
                raise ValueError(f"line_end ({line_end}) < line_start ({line_start})")
            needs_manual = bool(raw.get("requires_manual_verification", False))
            provenance = (
                ProvenanceLabel.REQUIRES_MANUAL_VERIFICATION
                if needs_manual
                else ProvenanceLabel.AI_SUGGESTED_FINDING
            )
            raw_path = str(raw["file_path"]).replace("\\", "/").strip()
            if raw_path.startswith("./"):
                raw_path = raw_path[2:]
            raw_cwe = str(raw.get("cwe_id") or "").strip().upper()
            cwe_id = raw_cwe if _CWE_RE.match(raw_cwe) else None
            finding = ReviewFinding(
                finding_id=_finding_id(batch.batch_id, raw),
                category=raw["category"],
                title=sanitize_ai_text(str(raw["title"]))[:160],
                description=sanitize_ai_text(str(raw["description"]))[:4_000],
                file_path=raw_path,
                line_start=line_start,
                line_end=line_end,
                evidence_snippet=redact_secrets(str(raw["evidence_snippet"]))[:4_000],
                why_it_matters=sanitize_ai_text(str(raw["why_it_matters"]))[:2_000],
                severity=raw["severity"],
                confidence_label=raw["confidence_label"],
                confidence_basis="llm_heuristic_uncalibrated",
                suggested_remediation=sanitize_ai_text(str(raw.get("suggested_remediation", "")))[:4_000],
                provenance=provenance,
                verification_state=(
                    VerificationState.MANUAL_CHECK_NEEDED
                    if needs_manual
                    else VerificationState.VERIFIED
                ),
                source_tools=[f"llm:{batch.batch_kind}"],
                cwe_id=cwe_id,
            )
            findings.append(finding)
        except (KeyError, TypeError, ValueError) as exc:
            rejected.append(
                RejectedFinding(
                    rejection_id="rej-item-" + hashlib.sha256(f"{batch.batch_id}:{exc}".encode()).hexdigest()[:10],
                    batch_id=batch.batch_id,
                    raw_file_path=str(raw.get("file_path", "")),
                    raw_title=str(raw.get("title", ""))[:120],
                    reason="schema_invalid",
                    detail=redact_secrets(str(exc))[:300],
                )
            )
    return findings, rejected


def _peak_rss_mb() -> float | None:
    try:
        import importlib

        resource = importlib.import_module("resource")
        getrusage = resource.getrusage
        usage_self = resource.RUSAGE_SELF
        # ru_maxrss is KB on Linux, bytes on macOS.
        rss = float(getrusage(usage_self).ru_maxrss)
        return round(rss / 1024.0, 2)
    except Exception:
        return None


def _sleep_backoff(attempt: int) -> None:
    base = min(12.0, 1.5 * (2 ** (attempt - 1)))
    time.sleep(base + random.uniform(0.0, 0.25))  # noqa: S311 - jitter only, non-crypto


class ReviewEngine:
    """Provider-independent orchestrator executing the 18-step PR Sentinel pipeline."""

    def __init__(
        self,
        *,
        model_provider: ModelProvider,
        limits: LimitsConfig | None = None,
        policy: ReviewPolicyConfig | None = None,
        scanners: list[SecurityScannerAdapter] | None = None,
        checkpoint_store: CheckpointStore | None = None,
        offline: bool = True,
        retention_days: int = 30,
        sleep_fn: Any = _sleep_backoff,
        intelligence: ReviewIntelligenceConfig | None = None,
        performance: PerformanceConfig | None = None,
        cancel_token: CancellationToken | None = None,
        progress_callback: ProgressCallback | None = None,
    ) -> None:
        self.model_provider = model_provider
        self.limits = limits or LimitsConfig()
        self.policy = policy or ReviewPolicyConfig()
        self.scanners = scanners
        self.checkpoint_store = checkpoint_store
        self.offline = offline
        self.retention_days = retention_days
        self._sleep_fn = sleep_fn
        self.intelligence = intelligence or ReviewIntelligenceConfig(enabled=False)
        self.performance = performance or PerformanceConfig()
        self.cancel_token = cancel_token or CancellationToken()
        self._progress = progress_callback
        self._parse_cache = (
            ParseResultCache(
                max_entries=self.performance.parse_cache_max_entries,
                ttl_s=3_600.0,
            )
            if self.performance.parse_cache_enabled
            else None
        )

    def _review_cache_key(
        self,
        normalized_diff: NormalizedDiff,
        prompt_version: str,
        workspace: Path | None,
        scanners_only: bool,
    ) -> str:
        """Cache identity includes diff, model/routing, policy, scanners, and review-affecting memory."""
        provider = self.model_provider
        scanner_names = sorted(
            getattr(s, "tool_name", type(s).__name__) for s in (self.scanners or [])
        )
        memory_sig: list[tuple[str, str]] = []
        if self.intelligence.enabled and self.intelligence.memory_enabled:
            list_memory = getattr(self.checkpoint_store, "list_memory", None)
            if callable(list_memory):
                repo_key = memory_repo_key(
                    normalized_diff.change.provider, normalized_diff.change.repo.display_name
                )
                try:
                    entries = list_memory(repo_key, limit=500)
                    memory_sig = sorted(
                        (e.memory_id, e.created_at)
                        for e in entries
                        if e.kind in ("false_positive", "convention", "accepted_fix")
                    )
                except Exception:
                    logger.debug("could not read memory for cache key", exc_info=True)
        routing_repr = (
            provider.routing.model_dump(mode="json")
            if hasattr(provider, "routing")
            else None
        )
        payload = {
            "diff_sha256": normalized_diff.diff_sha256,
            "provider": provider.provider_id,
            "model": provider.model_name,
            "base_url": getattr(provider, "base_url", ""),
            "routing": routing_repr,
            "prompt_version": prompt_version,
            "scanners_only": scanners_only,
            "scanners": scanner_names,
            "policy": self.policy.model_dump(mode="json"),
            "intelligence": self.intelligence.model_dump(mode="json"),
            "performance": {
                "cache_ttl_days": self.performance.cache_ttl_days,
                "parse_cache_enabled": self.performance.parse_cache_enabled,
                "parse_cache_max_entries": self.performance.parse_cache_max_entries,
            },
            "workspace_hash": (
                hashlib.sha256(str(workspace).encode("utf-8")).hexdigest()
                if workspace is not None
                else ""
            ),
            "memory": memory_sig,
        }
        raw = json.dumps(payload, sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()

    def _emit(self, stage: str, pct: float, detail: str, **extra: Any) -> None:
        if self._progress is None:
            return
        try:
            self._progress({"stage": stage, "percent": round(pct, 1), "detail": detail, **extra})
        except Exception:
            logger.debug("progress callback failed", exc_info=True)
    def review(
        self,
        normalized_diff: NormalizedDiff,
        *,
        workspace: Path | None = None,
        run_id: str | None = None,
        resume: bool = False,
        scanners_only: bool = False,
        prompt_version: str = PROMPT_VERSION,
    ) -> ReviewResult:
        """Execute Steps 4–18 against a normalized diff (zero Git provider coupling)."""
        if self.offline and not scanners_only and self.model_provider.is_external_egress:
            raise SecurityPolicyError(
                f"offline mode blocked external model provider {self.model_provider.provider_id!r}"
            )

        t_start = time.monotonic()
        started_at = utc_now_iso()
        actual_run_id = run_id or f"run-{uuid.uuid4().hex[:12]}"
        idem_key = _idempotency_key(
            normalized_diff,
            "scanners-only" if scanners_only else self.model_provider.provider_id,
            "none" if scanners_only else self.model_provider.model_name,
            prompt_version,
        )
        warnings = list(normalized_diff.warnings)
        metrics = ResourceMetrics()
        cancelled = False
        self._emit("initializing", 0.0, f"starting review {actual_run_id}")

        cache_key = (
            self._review_cache_key(normalized_diff, prompt_version, workspace, scanners_only)
            if self.performance.cache_enabled and not resume and not scanners_only
            else ""
        )
        if self.checkpoint_store is not None:
            self.checkpoint_store.init_run(
                run_id=actual_run_id,
                idempotency_key=idem_key,
                provider=normalized_diff.change.provider,
                repo_ref=normalized_diff.change.repo.display_name,
                pr_number=normalized_diff.change.number,
                base_sha=normalized_diff.change.base_sha,
                head_sha=normalized_diff.change.head_sha,
                diff_sha256=normalized_diff.diff_sha256,
                model_provider="scanners-only" if scanners_only else self.model_provider.provider_id,
                model_name="none" if scanners_only else self.model_provider.model_name,
                retention_days=self.retention_days,
            )

        if cache_key and self.checkpoint_store is not None:
            get_cached = getattr(self.checkpoint_store, "get_cached_review", None)
            if callable(get_cached):
                cached = get_cached(cache_key)
                if cached is not None:
                    cached_metrics = cached.metrics.model_copy(
                        update={"wall_time_s": round(time.monotonic() - t_start, 4)}
                    )
                    cache_metadata = {
                        **cached.metadata,
                        "cache_hit": True,
                        "cached_run_id": cached.run_id,
                        "cache_key": cache_key[:16],
                    }
                    hit = cached.model_copy(
                        deep=True,
                        update={
                            "run_id": actual_run_id,
                            "idempotency_key": idem_key,
                            "metrics": cached_metrics,
                            "started_at": started_at,
                            "finished_at": utc_now_iso(),
                            "metadata": cache_metadata,
                        },
                    )
                    self.checkpoint_store.save_final_result(hit)
                    self._emit(
                        "done",
                        100.0,
                        f"review {hit.run_id} served from cache",
                        run_id=hit.run_id,
                        cache_hit=True,
                    )
                    return hit

        # Step 5: Classify files and initialize File-Status Ledger (invariant: 100% accounted).
        ledger = FileStatusLedger()
        diffs_by_path: dict[str, FileDiff] = {}
        eligible_paths: list[str] = []
        for fdiff in normalized_diff.files:
            diffs_by_path[fdiff.file_path] = fdiff
            decision = classify_file(
                fdiff,
                max_file_bytes=self.limits.max_file_bytes,
                include_generated=self.policy.include_generated,
                extra_exclude_patterns=self.policy.exclude_patterns,
            )
            entry = FileStatusEntry(
                file_path=fdiff.file_path,
                old_path=fdiff.old_path,
                change_type=fdiff.change_type,
                classification=decision.classification,
                language=fdiff.language,
                parse_mode="skipped",
                status=FileStatus.PENDING if decision.llm_eligible else FileStatus.EXCLUDED,
                reason_code=None if decision.llm_eligible else decision.exclude_reason_code,
                reason_detail=None if decision.llm_eligible else decision.exclude_reason_detail,
                lines_added=fdiff.lines_added,
                lines_deleted=fdiff.lines_deleted,
                llm_eligible=decision.llm_eligible,
            )
            ledger.add(entry)
            if decision.llm_eligible:
                eligible_paths.append(fdiff.file_path)

        if self.checkpoint_store is not None:
            self.checkpoint_store.save_file_statuses(actual_run_id, ledger.entries())
        self._emit("classified", 8.0, f"classified {len(normalized_diff.files)} changed file(s)")

        # Step 6–8: Tree-sitter CST parsing + lightweight import/symbol dependency graph.
        parsed_files: dict[str, ParsedFileResult] = {}
        symbols_by_path = {}
        for fpath in eligible_paths:
            pkey = parse_cache_key(
                diffs_by_path[fpath],
                ast_max_bytes=self.limits.ast_max_bytes,
                parse_timeout_s=self.limits.parse_timeout_s,
            )
            parsed = self._parse_cache.get(pkey) if self._parse_cache is not None else None
            if parsed is None:
                parsed = parse_file_intelligence(
                    diffs_by_path[fpath],
                    ast_max_bytes=self.limits.ast_max_bytes,
                    parse_timeout_s=self.limits.parse_timeout_s,
                )
                if self._parse_cache is not None:
                    self._parse_cache.put(pkey, parsed)
            parsed_files[fpath] = parsed
            symbols_by_path[fpath] = parsed.symbols
            ledger.set_parse_mode(fpath, parsed.parse_mode)
            if parsed.warning:
                warnings.append(f"{fpath}: {parsed.warning}")

        graph = build_dependency_graph(parsed_files)
        digests = build_contract_digests(graph)

        # Step 9–10: Logical change grouping & token-budgeted context batching.
        groups = group_related_files(eligible_paths, graph.edges)
        batches, overflow_files = build_review_batches(
            groups,
            diffs_by_path,
            symbols_by_path,
            digests,
            batch_token_budget=self.limits.batch_token_budget,
            output_headroom_ratio=self.limits.output_headroom_ratio,
            prompt_version=prompt_version,
            max_batches=self.limits.max_batches,
        )
        for overflow_path in overflow_files:
            ledger.mark_failed(
                overflow_path,
                "max_batches_exceeded",
                f"exceeded configured max_batches ({self.limits.max_batches})",
            )

        # Step 11a: Run deterministic security scanners independently of LLM success!
        scanner_findings, scanner_records, scanner_warnings = run_security_scanners(
            normalized_diff.files,
            workspace=workspace,
            scanners=self.scanners,
            timeout_s=self.limits.scanner_timeout_s,
        )
        warnings.extend(scanner_warnings)
        self._emit("scanners_done", 25.0, f"ran security scanners; {len(scanner_findings)} finding(s)")
        overall_scanner_ok = any(r.status == "SCANNED" for r in scanner_records)
        for entry in ledger.entries():
            if entry.classification.value == "binary":
                ledger.set_scanner_status(entry.file_path, "NOT_APPLICABLE")
            else:
                ledger.set_scanner_status(entry.file_path, "SCANNED" if overall_scanner_ok else "DEGRADED")

        # Step 11b–12: Individual + Cross-File AI Review with bounded retries, circuit breaker, & resume!
        raw_ai_findings: list[ReviewFinding] = []
        rejected_findings: list[RejectedFinding] = []
        batch_id_by_finding: dict[str, str] = {}
        completed_cache: dict[str, tuple[str, list[ReviewFinding]]] = {}
        if resume and self.checkpoint_store is not None:
            completed_cache = self.checkpoint_store.load_completed_batches(actual_run_id)

        consecutive_failures = 0
        breaker_tripped = False
        file_batch_outcomes: dict[str, list[str]] = {p: [] for p in eligible_paths}
        injection_signals_seen: list[str] = []

        metrics.batches_total = len(batches)
        memory_store: Any = self.checkpoint_store
        repo_key = memory_repo_key(normalized_diff.change.provider, normalized_diff.change.repo.display_name)
        memory_ctx = MemoryContext()
        if self.intelligence.enabled and self.intelligence.memory_enabled and memory_store is not None:
            memory_ctx = load_memory_context(memory_store, repo_key)
        orchestrator: AgentOrchestrator | None = None
        if self.intelligence.enabled and not scanners_only:
            orchestrator = AgentOrchestrator(
                model_provider=self.model_provider,
                intelligence=self.intelligence,
                limits=self.limits,
                sleep_fn=self._sleep_fn,
                cancel_token=self.cancel_token,
                progress_callback=self._progress,
            )
            orchestrator.set_batch_total(len(batches))
        if scanners_only:
            for fpath in eligible_paths:
                ledger.mark_excluded(fpath, "scanners_only_mode", "LLM review skipped via --scanners-only")
        else:
            for batch in batches:
                for fpath in batch.file_paths:
                    if fpath in diffs_by_path and ledger.get(fpath) is not None:
                        ledger.add_batch(fpath, batch.batch_id)

                if self.cancel_token.is_cancelled():
                    cancelled = True
                    warnings.append("review cancelled by request before remaining batches ran")
                    break

                # Wall-clock run timeout check (leave remaining files PENDING -> partial=True).
                if time.monotonic() - t_start > self.limits.run_timeout_s:
                    warnings.append(
                        f"run_timeout_s ({self.limits.run_timeout_s}s) reached before {batch.batch_id}; "
                        "remaining files kept PENDING for --resume"
                    )
                    break

                if breaker_tripped:
                    continue

                # Resume shortcut: skip already-SUCCEEDED batch if input_hash still matches.
                cached = completed_cache.get(batch.batch_id)
                if cached is not None and cached[0] == batch.input_hash:
                    cached_findings = cached[1]
                    for cf in cached_findings:
                        batch_id_by_finding[cf.finding_id] = batch.batch_id
                    raw_ai_findings.extend(cached_findings)
                    metrics.batches_succeeded += 1
                    for fpath in batch.file_paths:
                        file_batch_outcomes.setdefault(fpath, []).append("ok")
                    continue

                if orchestrator is not None:
                    user_payload, signals = build_isolated_user_payload(
                        normalized_diff.change, batch, extra_untrusted=memory_ctx.prompt_text()
                    )
                    if signals:
                        injection_signals_seen.extend(signals)
                    outcome = orchestrator.review_batch(
                        batch,
                        user_payload,
                        deadline=t_start + self.limits.run_timeout_s,
                        injection_signals=signals,
                    )
                    raw_ai_findings.extend(outcome.findings)
                    rejected_findings.extend(outcome.rejected)
                    for f in outcome.findings:
                        batch_id_by_finding[f.finding_id] = batch.batch_id
                    metrics.inference_time_s += outcome.inference_time_s
                    metrics.retries_total += outcome.retries_total
                    metrics.tokens_estimated = metrics.tokens_estimated or outcome.tokens_estimated
                    warnings.extend(outcome.warnings)
                    record = outcome.record
                    if record is not None:
                        metrics.tokens_in += record.tokens_in
                        metrics.tokens_out += record.tokens_out
                    if outcome.cancelled:
                        cancelled = True
                        warnings.append("review cancelled by request during agent batch")
                        for fpath in batch.file_paths:
                            file_batch_outcomes.setdefault(fpath, []).append("fail:cancelled")
                        if self.checkpoint_store is not None and record is not None:
                            self.checkpoint_store.save_batch_result(actual_run_id, record, outcome.findings)
                        break
                    if outcome.succeeded:
                        metrics.batches_succeeded += 1
                        consecutive_failures = 0
                        for fpath in batch.file_paths:
                            file_batch_outcomes.setdefault(fpath, []).append("ok")
                    else:
                        metrics.batches_failed += 1
                        err_code = (record.error_code if record is not None else None) or "AGENT_ERROR"
                        err_detail = (record.error_detail if record is not None else None) or ""
                        consecutive_failures += 1
                        for fpath in batch.file_paths:
                            file_batch_outcomes.setdefault(fpath, []).append(f"fail:{err_code}")
                        warnings.append(f"{batch.batch_id} failed ({err_code}): {err_detail}")
                        if consecutive_failures >= self.limits.circuit_breaker_threshold:
                            breaker_tripped = True
                            metrics.circuit_breaker_tripped = True
                            warnings.append(
                                f"Circuit breaker tripped after {consecutive_failures} consecutive failures; "
                                "remaining files left PENDING for --resume."
                            )
                    if self.checkpoint_store is not None and record is not None:
                        self.checkpoint_store.save_batch_result(actual_run_id, record, outcome.findings)
                    self._emit(
                        "batch_done",
                        30.0 + 30.0 * min(1.0, metrics.batches_succeeded / max(1, len(batches))),
                        f"batch {batch.batch_id} complete",
                        batch_id=batch.batch_id,
                    )
                    continue
                user_payload, signals = build_isolated_user_payload(normalized_diff.change, batch)
                if signals:
                    injection_signals_seen.extend(signals)
                sys_prompt = (
                    SYSTEM_PROMPT_CROSS_FILE if batch.batch_kind == "cross_file" else SYSTEM_PROMPT_INDIVIDUAL
                )
                record = BatchExecutionRecord(
                    batch_id=batch.batch_id,
                    group_id=batch.group_id,
                    batch_kind=batch.batch_kind,
                    input_hash=batch.input_hash,
                    token_estimate=batch.token_estimate,
                    status="RUNNING",
                )
                max_attempts = 1 + self.limits.max_retries
                batch_findings: list[ReviewFinding] = []
                succeeded = False
                last_err_code = "MODEL_ERROR"
                last_err_msg = ""

                for attempt in range(1, max_attempts + 1):
                    record.attempts = attempt
                    call_t0 = time.monotonic()
                    try:
                        resp = self.model_provider.generate_structured(
                            system_prompt=sys_prompt,
                            user_payload=user_payload,
                            json_schema=FINDING_BATCH_SCHEMA,
                            timeout_s=self.limits.provider_timeout_s,
                        )
                        metrics.inference_time_s += time.monotonic() - call_t0
                        metrics.tokens_in += resp.tokens_in
                        metrics.tokens_out += resp.tokens_out
                        metrics.tokens_estimated = metrics.tokens_estimated or resp.tokens_estimated
                        record.tokens_in = resp.tokens_in
                        record.tokens_out = resp.tokens_out
                        record.latency_ms = resp.latency_ms

                        parsed_f, parsed_rej = _parse_model_findings(batch, resp.parsed_json)
                        rejected_findings.extend(parsed_rej)
                        # Tag source tool with actual model provider & name.
                        for f in parsed_f:
                            f.source_tools = [
                                f"{self.model_provider.provider_id}:{self.model_provider.model_name}"
                            ]
                            batch_id_by_finding[f.finding_id] = batch.batch_id
                        batch_findings = parsed_f
                        record.status = "SUCCEEDED"
                        succeeded = True
                        consecutive_failures = 0
                        break
                    except (ModelTimeoutError, ModelUnavailableError, ProviderRateLimitError) as exc:
                        metrics.inference_time_s += time.monotonic() - call_t0
                        last_err_code = exc.code
                        last_err_msg = redact_secrets(str(exc))[:300]
                        if attempt < max_attempts:
                            metrics.retries_total += 1
                            self._sleep_fn(attempt)
                    except ModelOutputError as exc:
                        metrics.inference_time_s += time.monotonic() - call_t0
                        last_err_code = exc.code
                        last_err_msg = redact_secrets(str(exc))[:300]
                        rejected_findings.append(
                            RejectedFinding(
                                rejection_id="rej-out-" + hashlib.sha256(f"{batch.batch_id}:{attempt}".encode()).hexdigest()[:10],
                                batch_id=batch.batch_id,
                                reason="schema_invalid",
                                detail=last_err_msg,
                            )
                        )
                        break

                if succeeded:
                    raw_ai_findings.extend(batch_findings)
                    metrics.batches_succeeded += 1
                    for fpath in batch.file_paths:
                        file_batch_outcomes.setdefault(fpath, []).append("ok")
                else:
                    record.status = "FAILED"
                    record.error_code = last_err_code
                    record.error_detail = last_err_msg
                    metrics.batches_failed += 1
                    consecutive_failures += 1
                    for fpath in batch.file_paths:
                        file_batch_outcomes.setdefault(fpath, []).append(f"fail:{last_err_code}")
                    warnings.append(f"{batch.batch_id} failed ({last_err_code}): {last_err_msg}")
                    if consecutive_failures >= self.limits.circuit_breaker_threshold:
                        breaker_tripped = True
                        metrics.circuit_breaker_tripped = True
                        warnings.append(
                            f"Circuit breaker tripped after {consecutive_failures} consecutive failures; "
                            "remaining files left PENDING for --resume."
                        )

                if self.checkpoint_store is not None:
                    self.checkpoint_store.save_batch_result(actual_run_id, record, batch_findings)

            # Finalize per-file statuses from batch outcomes (never hide partial failures!).
            for fpath in eligible_paths:
                ledger_entry = ledger.get(fpath)
                if ledger_entry is None or ledger_entry.status in (FileStatus.EXCLUDED, FileStatus.FAILED):
                    continue
                outcomes = file_batch_outcomes.get(fpath, [])
                if not outcomes:
                    continue  # Stays PENDING honestly!
                failures = [o for o in outcomes if o.startswith("fail:")]
                if failures:
                    code = failures[0].split(":", 1)[1].lower()
                    ledger.mark_failed(
                        fpath,
                        code,
                        f"{len(failures)}/{len(outcomes)} covering batch(es) failed ({code})",
                    )
                else:
                    ledger.mark_reviewed(fpath)

        if self.cancel_token.is_cancelled():
            cancelled = True
            if not any("cancel" in w.lower() for w in warnings):
                warnings.append("review cancelled by request")
        if injection_signals_seen:
            warnings.append(
                f"Detected {len(injection_signals_seen)} prompt-injection-like pattern(s) inside untrusted content "
                "(isolated inside delimiters; deterministic scanners unaffected)."
            )

        # Step 13: Regression analysis & deduplication/fusion of scanner + AI findings.
        combined_raw = [*scanner_findings, *raw_ai_findings]
        regression_analysis: RegressionAnalysis | None = None
        if self.intelligence.enabled:
            regression_analysis, regression_candidates = analyze_regressions(
                normalized_diff,
                parsed_files=parsed_files,
                graph=graph,
                workspace=workspace,
                memory=memory_ctx,
            )
            combined_raw.extend(regression_candidates)
        deduped, dup_merged = deduplicate_findings(combined_raw)
        metrics.duplicates_merged = dup_merged
        self._emit("consensus", 62.0, f"merged {len(combined_raw)} raw finding(s)")

        # Step 14: Deterministic evidence & line-location validation.
        verified, ev_rejected = validate_findings_evidence(
            deduped,
            diffs_by_path,
            batch_id_by_finding=batch_id_by_finding,
            include_context_lines=self.policy.include_context_lines,
        )
        rejected_findings.extend(ev_rejected)
        verified = apply_consensus(
            verified,
            known_false_positives=memory_ctx.known_false_positives if self.intelligence.enabled else None,
        )

        # Step 15: Rank, suppress, redact secrets & strip dangerous markdown.
        ranked, suppressed = rank_and_filter_findings(
            verified,
            min_severity=self.policy.min_severity,
            suppressed_rules=self.policy.suppressed_rules,
            suppressed_paths=self.policy.suppressed_paths,
            max_findings=self.policy.max_findings,
        )
        rejected_findings.extend(suppressed)
        metrics.evidence_rejected = len(rejected_findings)

        for finding in ranked:
            finding.title = sanitize_outbound_markdown(finding.title)[:160]
            finding.description = sanitize_outbound_markdown(finding.description)
            finding.evidence_snippet = redact_secrets(finding.evidence_snippet)
            finding.why_it_matters = sanitize_outbound_markdown(finding.why_it_matters)
            finding.suggested_remediation = sanitize_outbound_markdown(finding.suggested_remediation)
            if not finding.root_cause:
                finding.root_cause = finding.description[:2_000]
            else:
                finding.root_cause = sanitize_outbound_markdown(finding.root_cause)
            if not finding.impact:
                finding.impact = finding.why_it_matters[:2_000]
            else:
                finding.impact = sanitize_outbound_markdown(finding.impact)
            if not finding.validation_method:
                finding.validation_method = (
                    "Review the cited evidence in context and run related tests; confidence is not a runtime proof."
                )
            else:
                finding.validation_method = sanitize_outbound_markdown(finding.validation_method)
            if not finding.agents:
                finding.agents = [finding.agent]

        # Phase 2: bounded root-cause investigation and dry-run fix proposals.
        investigations: list[RootCauseInvestigation] = []
        fix_proposals: list[FixProposal] = []
        if self.intelligence.enabled and not cancelled and not self.cancel_token.is_cancelled():
            self._emit("investigation", 72.0, "investigating root causes")
            investigations = investigate_findings(
                ranked,
                diffs_by_path=diffs_by_path,
                parsed_files=parsed_files,
                graph=graph,
                workspace=workspace,
                max_depth=self.intelligence.investigation_max_depth,
                max_findings=self.intelligence.investigation_max_findings,
                token_budget=self.intelligence.investigation_token_budget,
            )
            if self.intelligence.fix_generation_enabled and not scanners_only:
                self._emit("fixes", 86.0, "generating safe fix proposals")
                fix_proposals = generate_fix_proposals(
                    ranked,
                    model_provider=self.model_provider,
                    diffs_by_path=diffs_by_path,
                    workspace=workspace,
                    graph=graph,
                    max_proposals=self.intelligence.fix_max_proposals,
                    test_timeout_s=self.intelligence.fix_test_timeout_s,
                    copy_max_bytes=self.intelligence.fix_isolated_copy_max_bytes,
                    provider_timeout_s=self.limits.provider_timeout_s,
                    dry_run=True,
                    cancel_token=self.cancel_token,
                )
        agent_runs: list[AgentExecutionRecord] = orchestrator.finalize_records(ranked) if orchestrator else []
        risk_score = calculate_risk_score(ranked)
        severity_counts = severity_distribution(ranked)
        intel = self.intelligence
        metrics.estimated_cost_usd = round(
            (metrics.tokens_in / 1000.0) * intel.input_cost_per_1k_usd
            + (metrics.tokens_out / 1000.0) * intel.output_cost_per_1k_usd,
            6,
        )
        if cancelled:
            self._emit("cancelled", 100.0, "review cancelled")
        else:
            self._emit("finalizing", 95.0, "finalizing review result")

        # Step 16–18: Enforce invariant, summarize completeness, persist & return.
        ledger.assert_invariant({f.file_path for f in normalized_diff.files})
        completeness = ledger.summarize()
        partial = completeness.failed_files > 0 or completeness.pending_files > 0
        if completeness.total_files == 0:
            status: RunStatus = "COMPLETED"
        elif partial:
            status = "PARTIAL" if (completeness.reviewed_files > 0 or completeness.excluded_files > 0 or scanner_findings) else "FAILED"
        else:
            status = "COMPLETED"
        if cancelled:
            status = "CANCELLED"
            partial = True

        metrics.wall_time_s = round(time.monotonic() - t_start, 4)
        metrics.inference_time_s = round(metrics.inference_time_s, 4)
        metrics.peak_rss_mb = _peak_rss_mb()

        result = ReviewResult(
            run_id=actual_run_id,
            idempotency_key=idem_key,
            status=status,
            partial=partial,
            change=normalized_diff.change,
            model_provider="scanners-only" if scanners_only else self.model_provider.provider_id,
            model_name="none" if scanners_only else self.model_provider.model_name,
            prompt_version=prompt_version,
            diff_sha256=normalized_diff.diff_sha256,
            ingestion_mode=normalized_diff.ingestion_mode,
            completeness=completeness,
            file_statuses=ledger.entries(),
            findings=ranked,
            rejected_findings=rejected_findings,
            scanner_executions=scanner_records,
            metrics=metrics,
            warnings=warnings,
            risk_score=risk_score,
            severity_distribution=severity_counts,
            agent_runs=agent_runs,
            investigations=investigations,
            fix_proposals=fix_proposals,
            regression_analysis=regression_analysis,
            memory_applied=(
                memory_ctx.applied_memory_ids
                if self.intelligence.enabled and self.intelligence.memory_enabled
                else []
            ),
            started_at=started_at,
            finished_at=utc_now_iso(),
            metadata={
                "dependency_edges": len(graph.edges),
                "change_groups": len(groups),
                "contract_digests": len(digests),
                "injection_signals_count": len(injection_signals_seen),
                "multi_agent_enabled": self.intelligence.enabled,
                "investigations": len(investigations),
                "fix_proposals": len(fix_proposals),
                "regression_issues": len(regression_analysis.issues) if regression_analysis else 0,
                "memory_records_applied": len(memory_ctx.applied_memory_ids),
            },
        )
        metadata = result.metadata
        metadata["cache_hit"] = False
        if self._parse_cache is not None:
            metadata["parse_cache"] = self._parse_cache.stats()
        result.metadata = metadata
        if self.checkpoint_store is not None:
            self.checkpoint_store.save_final_result(result)
            put_cached = getattr(self.checkpoint_store, "put_cached_review", None)
            if (
                cache_key
                and callable(put_cached)
                and result.status == "COMPLETED"
                and not result.partial
            ):
                try:
                    put_cached(
                        cache_key,
                        result,
                        ttl_days=self.performance.cache_ttl_days,
                        model_provider=result.model_provider,
                        model_name=result.model_name,
                    )
                except Exception:
                    logger.warning("failed to write review result cache", exc_info=True)
        if (
            self.intelligence.enabled
            and self.intelligence.memory_enabled
            and memory_store is not None
            and not cancelled
        ):
            try:
                record_run_memory(
                    memory_store,
                    result,
                    repo_key=repo_key,
                    ttl_days=self.intelligence.memory_ttl_days,
                )
            except Exception:
                logger.warning("failed to record repository review memory")
        self._emit("done", 100.0, f"review {result.run_id} finished with status {result.status}", run_id=result.run_id)
        return result
