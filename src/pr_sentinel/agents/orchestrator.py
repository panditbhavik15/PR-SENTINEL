"""Bounded parallel multi-agent batch execution with retries, timeouts, and progress."""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Any

from pr_sentinel.agents.base import (
    AgentSpec,
    CancellationToken,
    ProgressCallback,
    build_agent_spec,
)
from pr_sentinel.agents.parsing import parse_model_findings
from pr_sentinel.config import LimitsConfig, ReviewIntelligenceConfig
from pr_sentinel.core.models import (
    AgentExecutionRecord,
    AgentTimelineEvent,
    BatchExecutionRecord,
    RejectedFinding,
    ReviewBatch,
    ReviewFinding,
    utc_now_iso,
)
from pr_sentinel.core.redaction import redact_secrets
from pr_sentinel.errors import (
    ModelOutputError,
    ModelTimeoutError,
    ModelUnavailableError,
    ProviderRateLimitError,
    SentinelError,
)
from pr_sentinel.providers.llm.base import ModelProvider
from pr_sentinel.providers.llm.prompts import FINDING_BATCH_SCHEMA

logger = logging.getLogger("pr_sentinel.agents")


@dataclass
class AgentBatchOutcome:
    """Combined result of running all configured agents on one batch."""

    findings: list[ReviewFinding] = field(default_factory=list)
    rejected: list[RejectedFinding] = field(default_factory=list)
    record: BatchExecutionRecord | None = None
    warnings: list[str] = field(default_factory=list)
    injection_signals: list[str] = field(default_factory=list)
    inference_time_s: float = 0.0
    retries_total: int = 0
    tokens_estimated: bool = False
    succeeded: bool = False
    cancelled: bool = False


@dataclass
class _AgentCallResult:
    findings: list[ReviewFinding]
    rejected: list[RejectedFinding]
    tokens_in: int
    tokens_out: int
    tokens_estimated: bool
    latency_ms: int
    attempts: int
    inference_time_s: float
    retries: int
    succeeded: bool
    error_code: str
    error_detail: str
    cancelled: bool = False


class AgentOrchestrator:
    """Runs specialized agents for each batch with bounded concurrency and cooperative cancel."""

    def __init__(
        self,
        *,
        model_provider: ModelProvider,
        intelligence: ReviewIntelligenceConfig,
        limits: LimitsConfig,
        sleep_fn: Callable[[int], None],
        cancel_token: CancellationToken | None = None,
        progress_callback: ProgressCallback | None = None,
    ) -> None:
        self.model_provider = model_provider
        self.intelligence = intelligence
        self.limits = limits
        self._sleep_fn = sleep_fn
        self.cancel_token = cancel_token or CancellationToken()
        self._progress = progress_callback
        self._lock = threading.Lock()
        self.specs: list[AgentSpec] = [build_agent_spec(name) for name in intelligence.agents]
        self.records: dict[str, AgentExecutionRecord] = {
            spec.name: AgentExecutionRecord(agent=spec.name, status="PENDING") for spec in self.specs
        }

    def set_batch_total(self, total: int) -> None:
        with self._lock:
            for record in self.records.values():
                record.batches_total = total

    def _emit(self, stage: str, detail: str, **extra: Any) -> None:
        if self._progress is None:
            return
        try:
            self._progress({"stage": stage, "detail": detail, **extra})
        except Exception:
            logger.debug("agent progress callback failed", exc_info=True)

    def _timeline(self, agent: str, stage: str, detail: str, *, batch_id: str | None = None, duration_ms: int | None = None) -> None:
        event = AgentTimelineEvent(
            stage=stage,
            detail=redact_secrets(detail)[:300],
            agent=agent,
            batch_id=batch_id,
            duration_ms=duration_ms,
        )
        with self._lock:
            record = self.records.get(agent)
            if record is not None:
                record.timeline.append(event)
        self._emit(stage, detail, agent=agent, batch_id=batch_id, duration_ms=duration_ms)

    def _call_agent(
        self,
        spec: AgentSpec,
        batch: ReviewBatch,
        user_payload: str,
        *,
        deadline: float,
    ) -> _AgentCallResult:
        max_attempts = 1 + self.limits.max_retries
        started = time.monotonic()
        tokens_in = 0
        tokens_out = 0
        tokens_estimated = False
        attempts = 0
        retries = 0
        inference_time = 0.0
        last_err_code = "MODEL_ERROR"
        last_err_detail = ""
        findings: list[ReviewFinding] = []
        rejected: list[RejectedFinding] = []
        self._timeline(spec.name, "agent_batch_start", f"Starting {spec.name} for {batch.batch_id}", batch_id=batch.batch_id)
        for attempt in range(1, max_attempts + 1):
            if self.cancel_token.is_cancelled():
                self._timeline(spec.name, "agent_cancelled", "Cancellation requested", batch_id=batch.batch_id)
                return _AgentCallResult(
                    findings, rejected, tokens_in, tokens_out, tokens_estimated,
                    max(1, int((time.monotonic() - started) * 1000)), attempts, inference_time, retries,
                    False, "CANCELLED", "cancelled by request", True,
                )
            now = time.monotonic()
            if now > deadline:
                self._timeline(spec.name, "agent_timeout", "Run deadline reached before agent call", batch_id=batch.batch_id)
                return _AgentCallResult(
                    findings, rejected, tokens_in, tokens_out, tokens_estimated,
                    max(1, int((time.monotonic() - started) * 1000)), attempts, inference_time, retries,
                    False, "RUN_TIMEOUT", "run timeout reached", False,
                )
            attempts = attempt
            call_t0 = time.monotonic()
            try:
                timeout_s = max(1.0, min(self.limits.provider_timeout_s, self.intelligence.agent_timeout_s, deadline - now))
                response = self.model_provider.generate_structured(
                    system_prompt=spec.system_prompt,
                    user_payload=user_payload,
                    json_schema=FINDING_BATCH_SCHEMA,
                    timeout_s=timeout_s,
                )
                inference_time += time.monotonic() - call_t0
                tokens_in += response.tokens_in
                tokens_out += response.tokens_out
                tokens_estimated = tokens_estimated or response.tokens_estimated
                parsed_findings, parsed_rejected = parse_model_findings(
                    batch,
                    response.parsed_json,
                    agent=spec.name,
                    source_tools=[f"agent:{spec.name}", f"{self.model_provider.provider_id}:{self.model_provider.model_name}"],
                )
                findings.extend(parsed_findings)
                rejected.extend(parsed_rejected)
                self._timeline(
                    spec.name,
                    "agent_batch_done",
                    f"{spec.name} returned {len(parsed_findings)} finding(s) for {batch.batch_id}",
                    batch_id=batch.batch_id,
                    duration_ms=response.latency_ms,
                )
                return _AgentCallResult(
                    findings, rejected, tokens_in, tokens_out, tokens_estimated, response.latency_ms,
                    attempts, inference_time, retries, True, "", "",
                )
            except ModelOutputError as exc:
                inference_time += time.monotonic() - call_t0
                last_err_code = exc.code
                last_err_detail = redact_secrets(str(exc))[:300]
                rejected.append(
                    RejectedFinding(
                        rejection_id="rej-out-" + f"{batch.batch_id}:{spec.name}:{attempt}"[:24],
                        batch_id=batch.batch_id,
                        reason="schema_invalid",
                        detail=last_err_detail,
                    )
                )
                self._timeline(spec.name, "agent_error", f"Malformed agent output: {last_err_detail}", batch_id=batch.batch_id)
                break
            except (ModelTimeoutError, ModelUnavailableError, ProviderRateLimitError) as exc:
                inference_time += time.monotonic() - call_t0
                last_err_code = exc.code
                last_err_detail = redact_secrets(str(exc))[:300]
                self._timeline(spec.name, "agent_error", f"{exc.code}: {last_err_detail}", batch_id=batch.batch_id)
                if attempt < max_attempts and not self.cancel_token.is_cancelled():
                    retries += 1
                    self._sleep_fn(attempt)
            except SentinelError as exc:
                inference_time += time.monotonic() - call_t0
                last_err_code = exc.code
                last_err_detail = redact_secrets(str(exc))[:300]
                self._timeline(spec.name, "agent_error", f"{exc.code}: {last_err_detail}", batch_id=batch.batch_id)
                break
            except Exception as exc:
                inference_time += time.monotonic() - call_t0
                last_err_code = "AGENT_ERROR"
                last_err_detail = redact_secrets(str(exc))[:300]
                self._timeline(spec.name, "agent_error", f"Unexpected agent error: {last_err_detail}", batch_id=batch.batch_id)
                break
        return _AgentCallResult(
            findings, rejected, tokens_in, tokens_out, tokens_estimated,
            max(1, int((time.monotonic() - started) * 1000)), attempts, inference_time, retries,
            False, last_err_code, last_err_detail,
        )

    def review_batch(
        self,
        batch: ReviewBatch,
        user_payload: str,
        *,
        deadline: float,
        injection_signals: list[str] | None = None,
    ) -> AgentBatchOutcome:
        """Run all enabled agents for one batch with a bounded thread pool."""
        outcome = AgentBatchOutcome()
        if not self.specs:
            outcome.warnings.append("no review agents enabled; skipping AI review")
            outcome.record = BatchExecutionRecord(
                batch_id=batch.batch_id,
                group_id=batch.group_id,
                batch_kind=batch.batch_kind,
                input_hash=batch.input_hash,
                token_estimate=batch.token_estimate,
                status="SUCCEEDED",
            )
            outcome.succeeded = True
            return outcome
        if injection_signals:
            outcome.injection_signals.extend(injection_signals)
        results: dict[str, _AgentCallResult] = {}
        max_workers = max(1, min(self.intelligence.max_parallel_agents, len(self.specs)))
        with ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="pr-sentinel-agent") as pool:
            future_map = {
                pool.submit(self._call_agent, spec, batch, user_payload, deadline=deadline): spec
                for spec in self.specs
            }
            for future, spec in future_map.items():
                try:
                    results[spec.name] = future.result()
                except Exception as exc:  # defensive: worker failure must not kill review
                    results[spec.name] = _AgentCallResult(
                        [], [], 0, 0, False, 0, 0, 0.0, 0, False, "AGENT_ERROR", redact_secrets(str(exc))[:300]
                    )
        record = BatchExecutionRecord(
            batch_id=batch.batch_id,
            group_id=batch.group_id,
            batch_kind=batch.batch_kind,
            input_hash=batch.input_hash,
            token_estimate=batch.token_estimate,
            status="RUNNING",
        )
        any_success = False
        any_cancelled = False
        with self._lock:
            for spec in self.specs:
                result = results.get(spec.name)
                agent_record = self.records[spec.name]
                if result is None:
                    continue
                outcome.findings.extend(result.findings)
                outcome.rejected.extend(result.rejected)
                outcome.inference_time_s += result.inference_time_s
                outcome.retries_total += result.retries
                outcome.tokens_estimated = outcome.tokens_estimated or result.tokens_estimated
                agent_record.tokens_in += result.tokens_in
                agent_record.tokens_out += result.tokens_out
                agent_record.latency_ms += result.latency_ms
                agent_record.findings_raw += len(result.findings)
                record.tokens_in += result.tokens_in
                record.tokens_out += result.tokens_out
                record.attempts = max(record.attempts, result.attempts)
                record.latency_ms = max(record.latency_ms or 0, result.latency_ms)
                if result.cancelled:
                    any_cancelled = True
                    agent_record.status = "CANCELLED"
                    continue
                if result.succeeded:
                    any_success = True
                    agent_record.batches_completed += 1
                    agent_record.status = "SUCCEEDED"
                    agent_record.finished_at = utc_now_iso()
                else:
                    if agent_record.status in ("PENDING", "RUNNING", "SUCCEEDED"):
                        agent_record.status = "FAILED"
                    agent_record.error = result.error_detail
                    outcome.warnings.append(
                        f"agent {spec.name} failed on {batch.batch_id} ({result.error_code}): {result.error_detail}"
                    )
        if self.cancel_token.is_cancelled():
            any_cancelled = True
        if any_cancelled:
            outcome.cancelled = True
            record.status = "FAILED"
            record.error_code = "CANCELLED"
            record.error_detail = "cancelled by request"
            outcome.succeeded = False
        elif any_success:
            outcome.succeeded = True
            record.status = "SUCCEEDED"
        else:
            record.status = "FAILED"
            first_error = next((r for r in results.values() if r.error_code), None)
            record.error_code = first_error.error_code if first_error else "AGENT_ERROR"
            record.error_detail = first_error.error_detail if first_error else "all agents failed"
        outcome.record = record
        return outcome

    def finalize_records(self, findings_retained: list[ReviewFinding]) -> list[AgentExecutionRecord]:
        """Finalize per-agent summaries after consensus."""
        with self._lock:
            for name, record in self.records.items():
                if record.status == "PENDING":
                    record.status = "SKIPPED"
                if record.finished_at is None:
                    record.finished_at = utc_now_iso()
                record.findings_retained = sum(
                    1 for f in findings_retained if name == f.agent or name in f.agents
                )
        return list(self.records.values())
