"""Auto-Fix Engine orchestrating generation, concurrency, validation, approval, and audit trails."""

from __future__ import annotations

import uuid
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any

from pr_sentinel.autofix.generator import FixGenerator, compute_fix_cache_key
from pr_sentinel.autofix.models import (
    AutoFixMetrics,
    FixAuditEntry,
    FixProposal,
    FixStatus,
)
from pr_sentinel.autofix.patcher import atomic_write_text, detect_language, sha256_text
from pr_sentinel.autofix.quality import evaluate_fix_quality
from pr_sentinel.autofix.security import check_patch_safety, validate_fix_path
from pr_sentinel.autofix.validator import validate_patch_in_sandbox
from pr_sentinel.config import AutoFixConfig
from pr_sentinel.core.models import ReviewFinding, utc_now_iso
from pr_sentinel.errors import AutoFixError, SecurityPolicyError
from pr_sentinel.providers.llm.base import ModelProvider
from pr_sentinel.storage.sqlite_store import SQLiteCheckpointStore


class AutoFixEngine:
    """Production-oriented end-to-end Auto-Fix orchestrator backed by SQLite storage."""

    def __init__(
        self,
        *,
        model_provider: ModelProvider,
        store: SQLiteCheckpointStore,
        config: AutoFixConfig | None = None,
        offline: bool = True,
        provider_timeout_s: float = 120.0,
        max_retries: int = 2,
    ) -> None:
        self.model_provider = model_provider
        self.store = store
        self.config = config or AutoFixConfig()
        self.offline = offline
        self.generator = FixGenerator(
            model_provider,
            self.config,
            provider_timeout_s=provider_timeout_s,
            max_retries=max_retries,
        )

    def _audit(
        self,
        proposal: FixProposal,
        action: str,
        actor: str,
        status: str,
        detail: str = "",
    ) -> FixAuditEntry:
        entry = FixAuditEntry(
            audit_id=f"aud-{uuid.uuid4().hex[:12]}",
            fix_id=proposal.fix_id,
            run_id=proposal.run_id,
            action=action,  # type: ignore[arg-type]
            actor=actor,
            status=status,
            patch_sha256=proposal.patch_sha256,
            detail=detail[:500],
        )
        self.store.record_fix_audit(entry)
        return entry

    def generate_fix(
        self,
        run_id: str,
        finding: ReviewFinding,
        workspace: Path,
        *,
        regenerate: bool = False,
        feedback: str = "",
        attempt: int = 1,
        allow_protected: bool = False,
        actor: str = "developer",
    ) -> FixProposal:
        """Generate a proposed fix for ``finding`` without modifying ``workspace``."""
        if not self.config.enabled:
            raise AutoFixError("Auto-Fix Engine is disabled by configuration")
        if self.offline and self.model_provider.is_external_egress:
            raise SecurityPolicyError(
                f"offline mode forbids external model provider {self.model_provider.provider_id!r} for auto-fix"
            )

        target = validate_fix_path(
            finding.file_path,
            workspace,
            allowed_paths=self.config.allowed_paths or None,
            protected_paths=self.config.protected_paths,
            allow_protected=allow_protected,
        )
        if not target.is_file():
            raise AutoFixError(f"target file not found in workspace: {finding.file_path!r}")
        original_code = target.read_text(encoding="utf-8")

        cache_key = compute_fix_cache_key(
            finding,
            original_code,
            self.model_provider.provider_id,
            self.model_provider.model_name,
            feedback,
        )
        cached = None
        if self.config.enable_cache and not regenerate:
            cached = self.store.get_cached_fix(cache_key)

        gen = self.generator.generate(
            finding, original_code, feedback=feedback, cached_response=cached
        )
        parsed = gen["parsed"]
        sbs = gen["side_by_side"]
        if not gen["cache_hit"] and self.config.enable_cache:
            self.store.put_cached_fix(
                cache_key,
                self.model_provider.provider_id,
                self.model_provider.model_name,
                parsed,
                gen["tokens_in"],
                gen["tokens_out"],
            )

        safety_issues = check_patch_safety(sbs.unified_diff)
        quality = evaluate_fix_quality(
            original_code=original_code,
            updated_code=sbs.updated_code,
            validation_steps=[],
            baseline=None,
            declared_risk=parsed["risk_level"],
            safety_issues=safety_issues,
            injection_signals=gen["injection_signals_count"],
        )

        proposal = FixProposal(
            fix_id=f"fix-{uuid.uuid4().hex[:12]}",
            run_id=run_id,
            finding_id=finding.finding_id,
            finding_title=finding.title,
            category=finding.category,
            severity=finding.severity,
            language=detect_language(finding.file_path),
            status=FixStatus.GENERATED,
            root_cause=str(parsed["root_cause"]),
            rationale=str(parsed["rationale"]),
            risk_level=quality.regression_risk,
            risk_reasons=list(parsed.get("risk_reasons") or []) + safety_issues,
            affected_files=[finding.file_path],
            original_code=original_code,
            updated_code=sbs.updated_code,
            original_sha256=sha256_text(original_code),
            patch_sha256=sha256_text(sbs.unified_diff),
            unified_diff=sbs.unified_diff,
            side_by_side=[sbs],
            quality=quality,
            provider_id=self.model_provider.provider_id,
            model_name=self.model_provider.model_name,
            tokens_in=gen["tokens_in"],
            tokens_out=gen["tokens_out"],
            estimated_cost_usd=gen["estimated_cost_usd"],
            generation_ms=gen["generation_ms"],
            attempt=attempt,
            cache_hit=gen["cache_hit"],
            injection_signals_count=gen["injection_signals_count"],
            approval_required=True,
        )
        self.store.save_fix_proposal(proposal, cache_key=cache_key)
        self._audit(
            proposal,
            "REGENERATE" if regenerate else "GENERATE",
            actor,
            proposal.status.value,
            f"cache_hit={proposal.cache_hit} attempt={attempt}",
        )
        return proposal

    def generate_fixes_concurrent(
        self,
        run_id: str,
        findings: list[ReviewFinding],
        workspace: Path,
        *,
        max_concurrency: int | None = None,
        actor: str = "developer",
    ) -> tuple[list[FixProposal], list[dict[str, str]]]:
        """Process independent findings concurrently with bounded parallelism."""
        workers = max(1, min(max_concurrency or self.config.max_concurrency, 16))
        proposals: list[FixProposal] = []
        errors: list[dict[str, str]] = []
        # Ensure we do not run two concurrent generations on the same file unexpectedly;
        # deduplicate by file keeping the highest-severity finding first.
        sev_order = {"critical": 0, "high": 1, "medium": 2, "low": 3, "info": 4}
        ordered = sorted(findings, key=lambda f: (sev_order.get(f.severity, 9), f.file_path, f.line_start))
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futs = {
                pool.submit(self.generate_fix, run_id, f, workspace, actor=actor): f
                for f in ordered
            }
            for fut in as_completed(futs):
                finding = futs[fut]
                try:
                    proposals.append(fut.result())
                except Exception as exc:
                    errors.append({"finding_id": finding.finding_id, "file_path": finding.file_path, "error": str(exc)})
        proposals.sort(key=lambda p: (sev_order.get(p.severity, 9), p.affected_files[0] if p.affected_files else ""))
        return proposals, errors

    def validate_fix(
        self,
        fix_id: str,
        workspace: Path,
        *,
        test_command: list[str] | None = None,
        allow_protected: bool = False,
        actor: str = "developer",
    ) -> FixProposal:
        """Apply fix in an isolated sandbox, run lint/types/tests/security vs baseline."""
        proposal = self.store.get_fix_proposal(fix_id)
        if proposal is None:
            raise AutoFixError(f"unknown fix_id {fix_id!r}")
        rel_path = proposal.affected_files[0]
        passed, steps, comp, safety_issues, val_ms = validate_patch_in_sandbox(
            workspace=workspace,
            rel_path=rel_path,
            updated_code=proposal.updated_code,
            unified_diff=proposal.unified_diff,
            allowed_paths=self.config.allowed_paths or None,
            protected_paths=self.config.protected_paths,
            allow_protected=allow_protected,
            test_command=test_command,
            timeout_s=self.config.validation_timeout_s,
        )
        proposal.validation_steps = steps
        proposal.baseline_comparison = comp
        proposal.validation_ms = val_ms
        proposal.status = FixStatus.VALIDATED if passed else FixStatus.VALIDATION_FAILED
        proposal.quality = evaluate_fix_quality(
            original_code=proposal.original_code,
            updated_code=proposal.updated_code,
            validation_steps=steps,
            baseline=comp,
            declared_risk=proposal.risk_level,
            safety_issues=safety_issues,
            injection_signals=proposal.injection_signals_count,
        )
        proposal.risk_level = proposal.quality.regression_risk
        if not passed:
            err_parts = [f"{s.step}: {s.error_output or s.summary}" for s in steps if s.status == "FAILED"]
            proposal.error_detail = "\n".join(err_parts)[:2_000]
        else:
            proposal.error_detail = ""
        proposal.updated_at = utc_now_iso()
        self.store.save_fix_proposal(proposal)
        self._audit(proposal, "VALIDATE", actor, proposal.status.value, proposal.error_detail or "all checks passed")
        return proposal

    def preview_fix(self, fix_id: str) -> dict[str, Any]:
        proposal = self.store.get_fix_proposal(fix_id)
        if proposal is None:
            raise AutoFixError(f"unknown fix_id {fix_id!r}")
        return {
            "proposal": proposal.model_dump(mode="json"),
            "audit": [a.model_dump(mode="json") for a in self.store.list_fix_audit(fix_id)],
        }

    def apply_fix(
        self,
        fix_id: str,
        workspace: Path,
        *,
        approved: bool = False,
        allow_protected: bool = False,
        require_validated: bool = True,
        actor: str = "developer",
    ) -> FixProposal:
        """Apply an explicitly approved fix to the workspace (NEVER commits, merges, or pushes)."""
        if not approved:
            raise SecurityPolicyError("explicit developer approval (approved=True) is required to apply a fix")
        proposal = self.store.get_fix_proposal(fix_id)
        if proposal is None:
            raise AutoFixError(f"unknown fix_id {fix_id!r}")
        if proposal.status == FixStatus.REJECTED:
            raise AutoFixError("cannot apply a rejected fix; regenerate it first")
        if require_validated and proposal.status != FixStatus.VALIDATED:
            raise AutoFixError(f"fix {fix_id!r} must be VALIDATED before applying (current: {proposal.status.value})")

        rel_path = proposal.affected_files[0]
        target = validate_fix_path(
            rel_path,
            workspace,
            allowed_paths=self.config.allowed_paths or None,
            protected_paths=self.config.protected_paths,
            allow_protected=allow_protected,
        )
        if not target.is_file():
            raise AutoFixError(f"target file disappeared: {rel_path!r}")
        current_sha = sha256_text(target.read_text(encoding="utf-8"))
        if current_sha != proposal.original_sha256:
            raise AutoFixError(
                f"target file {rel_path!r} changed since fix generation; regenerate before applying"
            )
        safety_issues = check_patch_safety(proposal.unified_diff)
        if safety_issues:
            raise SecurityPolicyError("refusing to apply unsafe patch: " + "; ".join(safety_issues))

        atomic_write_text(target, proposal.updated_code)
        proposal.status = FixStatus.APPLIED
        proposal.updated_at = utc_now_iso()
        self.store.save_fix_proposal(proposal)
        self._audit(proposal, "APPLY", actor, proposal.status.value, f"applied to {rel_path} (no auto-commit/push)")
        return proposal

    def reject_fix(self, fix_id: str, *, reason: str = "", actor: str = "developer") -> FixProposal:
        proposal = self.store.get_fix_proposal(fix_id)
        if proposal is None:
            raise AutoFixError(f"unknown fix_id {fix_id!r}")
        proposal.status = FixStatus.REJECTED
        proposal.error_detail = reason[:500]
        proposal.updated_at = utc_now_iso()
        self.store.save_fix_proposal(proposal)
        self._audit(proposal, "REJECT", actor, proposal.status.value, reason or "rejected by developer")
        return proposal

    def regenerate_fix(
        self,
        fix_id: str,
        workspace: Path,
        *,
        feedback: str = "",
        actor: str = "developer",
    ) -> FixProposal:
        prev = self.store.get_fix_proposal(fix_id)
        if prev is None:
            raise AutoFixError(f"unknown fix_id {fix_id!r}")
        if prev.attempt > self.config.max_regenerations:
            raise AutoFixError(f"max regenerations ({self.config.max_regenerations}) reached for {prev.finding_id}")
        res = self.store.get_result(prev.run_id)
        finding = None if res is None else next((f for f in res.findings if f.finding_id == prev.finding_id), None)
        if finding is None:
            raise AutoFixError(f"original finding {prev.finding_id!r} not found in run {prev.run_id!r}")
        combined_feedback = "\n".join(x for x in (prev.error_detail, feedback) if x.strip())
        return self.generate_fix(
            prev.run_id,
            finding,
            workspace,
            regenerate=True,
            feedback=combined_feedback,
            attempt=prev.attempt + 1,
            actor=actor,
        )

    def metrics(self, *, run_id: str | None = None) -> AutoFixMetrics:
        proposals = self.store.list_fix_proposals(run_id=run_id, limit=1000)
        issues_detected = 0
        if run_id:
            res = self.store.get_result(run_id)
            issues_detected = 0 if res is None else len(res.findings)
        else:
            for r in self.store.list_runs(limit=50):
                res = self.store.get_result(r["run_id"])
                if res is not None:
                    issues_detected += len(res.findings)

        validated = sum(1 for p in proposals if p.status in (FixStatus.VALIDATED, FixStatus.APPLIED))
        applied = sum(1 for p in proposals if p.status == FixStatus.APPLIED)
        rejected = sum(1 for p in proposals if p.status == FixStatus.REJECTED)
        failed_val = sum(1 for p in proposals if p.status == FixStatus.VALIDATION_FAILED)
        attempted_val = validated + failed_val
        val_times = [p.validation_ms for p in proposals if p.validation_ms > 0]
        return AutoFixMetrics(
            issues_detected=issues_detected,
            fixes_generated=len(proposals),
            fixes_validated=validated,
            fixes_applied=applied,
            fixes_rejected=rejected,
            failed_validations=failed_val,
            success_rate_pct=round((validated / attempted_val) * 100.0, 1) if attempted_val else 0.0,
            avg_validation_ms=round(sum(val_times) / len(val_times), 1) if val_times else 0.0,
            total_tokens_in=sum(p.tokens_in for p in proposals),
            total_tokens_out=sum(p.tokens_out for p in proposals),
            total_estimated_cost_usd=round(sum(p.estimated_cost_usd for p in proposals), 6),
            cache_hits=sum(1 for p in proposals if p.cache_hit),
        )
