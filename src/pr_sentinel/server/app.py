"""FastAPI self-hosted server exposing review runs, completeness ledger, webhooks, and SPA."""

from __future__ import annotations

import hmac
import ipaddress
import json
import logging
import threading
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import Any

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from starlette.exceptions import HTTPException as StarletteHTTPException

from pr_sentinel import __version__
from pr_sentinel.agents.consensus import finding_fingerprint
from pr_sentinel.agents.fixes import apply_fix_proposal
from pr_sentinel.agents.memory import (
    record_accepted_fix_memory,
    record_feedback_memory,
)
from pr_sentinel.autofix.engine import AutoFixEngine
from pr_sentinel.autonomous.agents import CoordinatorAgent
from pr_sentinel.autonomous.indexer import RepositoryIntelligenceEngine
from pr_sentinel.autonomous.models import RepoEvent, RepoEventType
from pr_sentinel.autonomous.monitor import RepositoryMonitor
from pr_sentinel.config import SentinelConfig, load_config
from pr_sentinel.core.engine import ReviewEngine
from pr_sentinel.core.models import FixProposal, ReviewResult
from pr_sentinel.core.redaction import redact_secrets
from pr_sentinel.errors import AutoFixError, AutonomousError, SecurityPolicyError, SentinelError
from pr_sentinel.exporters.json_export import export_json
from pr_sentinel.exporters.markdown import export_markdown
from pr_sentinel.exporters.sarif import export_gitlab_code_climate, export_sarif
from pr_sentinel.providers.git.base import ReviewTarget
from pr_sentinel.providers.git.bitbucket import verify_bitbucket_webhook_signature
from pr_sentinel.providers.git.github import verify_github_webhook_signature
from pr_sentinel.providers.git.gitlab import verify_gitlab_webhook_token
from pr_sentinel.providers.git.local import LocalGitAdapter
from pr_sentinel.providers.llm.base import ModelProvider
from pr_sentinel.providers.llm.factory import build_provider
from pr_sentinel.security.scanners import GitleaksAdapter, OpengrepAdapter, OsvScannerAdapter
from pr_sentinel.server.jobs import JobRegistry
from pr_sentinel.storage.sqlite_store import SQLiteCheckpointStore

STATIC_DIR = Path(__file__).resolve().parent / "static"
MAX_WEBHOOK_BYTES = 1_000_000
logger = logging.getLogger("pr_sentinel.server")


def _is_loopback_client(host: str | None) -> bool:
    """True only for local/loopback clients (plus Starlette's in-process test client)."""
    if not host:
        return False
    normalized = host.strip().lower().strip("[]")
    if normalized == "testclient":
        return True
    try:
        return ipaddress.ip_address(normalized).is_loopback
    except ValueError:
        return normalized == "localhost"


async def _read_limited_body(request: Request, max_bytes: int) -> bytes:
    """Read a request body with a hard byte limit so webhooks cannot exhaust memory."""
    chunks: list[bytes] = []
    total = 0
    async for chunk in request.stream():
        total += len(chunk)
        if total > max_bytes:
            raise HTTPException(status_code=413, detail="request body too large")
        chunks.append(chunk)
    return b"".join(chunks)


def _decode_json_object(body: bytes) -> dict[str, Any] | None:
    if not body:
        return {}
    try:
        payload = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return None
    return payload if isinstance(payload, dict) else None


class TriggerLocalRunRequest(BaseModel):
    patch_path: str | None = None
    local_repo_path: str | None = None
    base_ref: str = "main"
    head_ref: str = "HEAD"
    model_provider: str | None = None
    scanners_only: bool = False


class FeedbackRequest(BaseModel):
    verdict: str
    note: str = ""


class FixApplyRequest(BaseModel):
    approved: bool = False
    approved_by: str = "human"
    workspace_path: str = ""


class ConventionRequest(BaseModel):
    repo_key: str
    conventions: str


def _result_payload(result: ReviewResult) -> dict[str, Any]:
    """Serialize a result without resending full replacement file content."""
    data = result.model_dump(mode="json")
    for proposal in data.get("fix_proposals", []):
        if isinstance(proposal, dict):
            proposal.pop("new_content", None)
    return data
class GenerateFixRequest(BaseModel):
    run_id: str
    finding_id: str | None = None
    finding_ids: list[str] | None = None
    workspace_path: str = "."
    model_provider: str | None = None
    regenerate: bool = False
    feedback: str = ""
    allow_protected: bool = False
    actor: str = "developer"


class ValidateFixRequest(BaseModel):
    workspace_path: str = "."
    test_command: list[str] | None = None
    allow_protected: bool = False
    actor: str = "developer"


class ApplyFixRequest(BaseModel):
    workspace_path: str = "."
    approved: bool = False
    allow_protected: bool = False
    require_validated: bool = True
    actor: str = "developer"


class RejectFixRequest(BaseModel):
    reason: str = ""
    actor: str = "developer"


class RegenerateFixRequest(BaseModel):
    workspace_path: str = "."
    feedback: str = ""
    model_provider: str | None = None
    actor: str = "developer"


class IndexRepoRequest(BaseModel):
    repo_id: str
    workspace_path: str = "."


class RunAutonomousRequest(BaseModel):
    repo_id: str = ""
    local_repo_path: str = "."
    base_ref: str = "main"
    head_ref: str = "HEAD"
    patch_path: str | None = None
    pr_number: int | None = None
    event_type: str = "manual_scan"
    model_provider: str | None = None
    generate_fixes: bool = True
    run_regression_tests: bool = False


def _build_model_provider(config: SentinelConfig, override: str | None = None) -> ModelProvider:
    name = override or config.model_provider
    try:
        return build_provider(config, name)
    except SentinelError as exc:
        raise HTTPException(status_code=400, detail=exc.code + ": " + str(exc)) from exc


def _error(status: int, code: str, message: str, *, retryable: bool = False) -> JSONResponse:
    return JSONResponse(
        status_code=status,
        content={
            "error": {
                "code": code,
                "message": message,
                "request_id": uuid.uuid4().hex[:12],
                "retryable": retryable,
            }
        },
    )


def create_app(
    config: SentinelConfig | None = None,
    store: SQLiteCheckpointStore | None = None,
    provider_factory: Callable[[SentinelConfig, str | None], ModelProvider] | None = None,
) -> FastAPI:
    cfg = config or load_config()
    db = store or SQLiteCheckpointStore(cfg.db_path)
    provider_builder = provider_factory or _build_model_provider
    jobs = JobRegistry()
    job_slots = threading.BoundedSemaphore(cfg.performance.max_concurrent_jobs)

    app = FastAPI(title="PR Sentinel", version=__version__, docs_url="/api/docs")
    app.state.config = cfg
    app.state.store = db
    app.state.jobs = jobs

    @app.exception_handler(StarletteHTTPException)
    async def _http_error_handler(request: Request, exc: StarletteHTTPException) -> JSONResponse:
        del request
        code = {
            401: "UNAUTHORIZED",
            403: "FORBIDDEN",
            404: "NOT_FOUND",
            413: "PAYLOAD_TOO_LARGE",
            422: "INVALID_REQUEST",
        }.get(exc.status_code, "HTTP_ERROR")
        detail = exc.detail if isinstance(exc.detail, str) else "request failed"
        return _error(exc.status_code, code, redact_secrets(detail)[:300])

    @app.exception_handler(RequestValidationError)
    async def _validation_error_handler(request: Request, exc: RequestValidationError) -> JSONResponse:
        del request
        problems = []
        for err in exc.errors()[:10]:
            loc = ".".join(str(part) for part in err.get("loc", ()))
            problems.append(f"{loc}: {err.get('msg', 'invalid value')}")
        return _error(422, "INVALID_REQUEST", "; ".join(problems)[:500])

    def require_api_auth(request: Request, authorization: str | None = Header(default=None)) -> None:
        expected = cfg.server_api_token.get_secret_value()
        if not expected:
            # Local dev mode without a token is allowed only for loopback clients.
            client_host = request.client.host if request.client else None
            if not _is_loopback_client(client_host):
                raise HTTPException(
                    status_code=401,
                    detail="server API token is not configured; non-loopback clients are refused",
                )
            return
        if not authorization or not authorization.startswith("Bearer "):
            raise HTTPException(status_code=401, detail="missing bearer token")
        supplied = authorization.removeprefix("Bearer ").strip()
        if not hmac.compare_digest(expected, supplied):
            raise HTTPException(status_code=401, detail="invalid bearer token")

    @app.get("/api/v1/health")
    def health() -> dict[str, str]:
        return {"status": "ok", "version": __version__}

    @app.get("/api/v1/ready")
    def ready() -> dict[str, Any]:
        scanners = [GitleaksAdapter().detect(), OsvScannerAdapter().detect(), OpengrepAdapter().detect()]
        model = provider_builder(cfg, None)
        if cfg.offline and model.is_external_egress:
            model_health: dict[str, Any] = {
                "available": False,
                "provider_id": model.provider_id,
                "model_name": model.model_name,
                "detail": "blocked by offline policy",
            }
        else:
            model_health = model.healthcheck().__dict__
        return {
            "status": "ready",
            "db_schema_version": db.schema_version,
            "model_health": model_health,
            "scanners": [s.__dict__ for s in scanners],
            "git_providers": [
                {"name": "local", "status": "LIVE-INTEGRATION-TESTED"},
                {"name": "github", "status": "MOCK-TESTED"},
                {"name": "gitlab", "status": "MOCK-TESTED"},
                {"name": "bitbucket", "status": "MOCK-TESTED"},
            ],
            "intelligence": cfg.intelligence.model_dump(),
            "model_routing": cfg.model_routing.model_dump(),
            "performance": cfg.performance.model_dump(),
            "ci_policy": cfg.ci_policy.model_dump(),
            "autofix": cfg.autofix.model_dump(),
            "autonomous": cfg.autonomous.model_dump(),
        }

    @app.get("/api/v1/config", dependencies=[Depends(require_api_auth)])
    def get_config() -> dict[str, object]:
        return cfg.safe_summary()

    @app.post("/api/v1/webhooks/github")
    async def webhook_github(
        request: Request,
        x_hub_signature_256: str = Header(default=""),
        x_github_delivery: str = Header(default=""),
    ) -> Response:
        body = await _read_limited_body(request, MAX_WEBHOOK_BYTES)
        secret = cfg.github_webhook_secret.get_secret_value()
        if not verify_github_webhook_signature(body, x_hub_signature_256, secret):
            return _error(401, "INVALID_SIGNATURE", "missing or invalid GitHub webhook signature")
        payload = _decode_json_object(body)
        if payload is None:
            return _error(400, "INVALID_PAYLOAD", "GitHub webhook payload must be a JSON object")
        if x_github_delivery and not db.record_webhook_delivery(x_github_delivery, "github"):
            return JSONResponse(status_code=200, content={"accepted": False, "duplicate": True})
        return JSONResponse(
            status_code=202,
            content={"accepted": True, "provider": "github", "action": payload.get("action", "unknown")},
        )

    @app.post("/api/v1/webhooks/gitlab")
    async def webhook_gitlab(
        request: Request,
        x_gitlab_token: str = Header(default=""),
        x_gitlab_event_uuid: str = Header(default=""),
    ) -> Response:
        secret = cfg.gitlab_webhook_token.get_secret_value()
        if not verify_gitlab_webhook_token(x_gitlab_token, secret):
            return _error(401, "INVALID_SIGNATURE", "missing or invalid GitLab webhook token")
        body = await _read_limited_body(request, MAX_WEBHOOK_BYTES)
        payload = _decode_json_object(body)
        if payload is None:
            return _error(400, "INVALID_PAYLOAD", "GitLab webhook payload must be a JSON object")
        if x_gitlab_event_uuid and not db.record_webhook_delivery(x_gitlab_event_uuid, "gitlab"):
            return JSONResponse(status_code=200, content={"accepted": False, "duplicate": True})
        return JSONResponse(status_code=202, content={"accepted": True, "provider": "gitlab"})

    @app.post("/api/v1/webhooks/bitbucket")
    async def webhook_bitbucket(
        request: Request,
        x_hub_signature: str = Header(default=""),
        x_request_uuid: str = Header(default=""),
    ) -> Response:
        body = await _read_limited_body(request, MAX_WEBHOOK_BYTES)
        secret = cfg.bitbucket_webhook_secret.get_secret_value()
        if not verify_bitbucket_webhook_signature(body, x_hub_signature, secret):
            return _error(401, "INVALID_SIGNATURE", "missing or invalid Bitbucket webhook signature")
        payload = _decode_json_object(body)
        if payload is None:
            return _error(400, "INVALID_PAYLOAD", "Bitbucket webhook payload must be a JSON object")
        if x_request_uuid and not db.record_webhook_delivery(x_request_uuid, "bitbucket"):
            return JSONResponse(status_code=200, content={"accepted": False, "duplicate": True})
        return JSONResponse(status_code=202, content={"accepted": True, "provider": "bitbucket"})

    def _prepare_run(req: TriggerLocalRunRequest) -> tuple[ReviewTarget, Path | None] | JSONResponse:
        if req.patch_path:
            return ReviewTarget(repo_ref=Path(req.patch_path).stem, patch_file=Path(req.patch_path)), None
        repo_path = Path(req.local_repo_path or ".").resolve()
        if not repo_path.is_dir():
            return _error(400, "INVALID_REQUEST", "local_repo_path is not an existing directory")
        target = ReviewTarget(
            repo_ref=repo_path.name,
            local_path=repo_path,
            base_ref=req.base_ref,
            head_ref=req.head_ref,
        )
        return target, repo_path

    @app.post("/api/v1/runs", dependencies=[Depends(require_api_auth)], status_code=201)
    def trigger_local_run(req: TriggerLocalRunRequest) -> Any:
        adapter = LocalGitAdapter()
        provider = provider_builder(cfg, req.model_provider)
        prepared = _prepare_run(req)
        if isinstance(prepared, JSONResponse):
            return prepared
        target, workspace = prepared
        try:
            diff = adapter.fetch_diff(target)
            engine = ReviewEngine(
                model_provider=provider,
                limits=cfg.limits,
                policy=cfg.policy,
                checkpoint_store=db,
                offline=cfg.offline,
                retention_days=cfg.retention_days,
                intelligence=cfg.intelligence,
                performance=cfg.performance,
            )
            result = engine.review(diff, workspace=workspace, scanners_only=req.scanners_only)
            return _result_payload(result)
        except SentinelError as exc:
            return _error(400, exc.code, redact_secrets(str(exc))[:300], retryable=exc.retryable)
        except Exception:
            logger.exception("review run failed unexpectedly")
            return _error(500, "INTERNAL_ERROR", "review run failed due to an internal error")

    def _run_job(
        job_id: str,
        req: TriggerLocalRunRequest,
        provider: ModelProvider,
        target: ReviewTarget,
        workspace: Path | None,
        cancel_token: Any,
    ) -> None:
        acquired = False
        try:
            while not acquired:
                if cancel_token.is_cancelled():
                    jobs.set_status(job_id, "CANCELLED", detail="cancelled while queued")
                    return
                acquired = job_slots.acquire(timeout=0.1)
            if cancel_token.is_cancelled():
                jobs.set_status(job_id, "CANCELLED", detail="cancelled while queued")
                return
            jobs.set_status(job_id, "RUNNING", detail="review started")
            diff = LocalGitAdapter().fetch_diff(target)
            engine = ReviewEngine(
                model_provider=provider,
                limits=cfg.limits,
                policy=cfg.policy,
                checkpoint_store=db,
                offline=cfg.offline,
                retention_days=cfg.retention_days,
                intelligence=cfg.intelligence,
                performance=cfg.performance,
                cancel_token=cancel_token,
                progress_callback=lambda event: jobs.update_progress(job_id, event),
            )
            result = engine.review(diff, workspace=workspace, scanners_only=req.scanners_only)
            jobs.set_status(
                job_id,
                result.status,
                detail=f"run {result.run_id} finished",
                run_id=result.run_id,
            )
        except SentinelError as exc:
            jobs.set_status(job_id, "FAILED", detail="review failed", error=redact_secrets(str(exc))[:300])
        except Exception:
            logger.exception("async review job failed unexpectedly")
            jobs.set_status(job_id, "FAILED", detail="review failed", error="internal error")
        finally:
            if acquired:
                job_slots.release()

    @app.post("/api/v1/jobs", dependencies=[Depends(require_api_auth)], status_code=202)
    def create_job(req: TriggerLocalRunRequest) -> Any:
        provider = provider_builder(cfg, req.model_provider)
        prepared = _prepare_run(req)
        if isinstance(prepared, JSONResponse):
            return prepared
        target, workspace = prepared
        job = jobs.create()
        thread = threading.Thread(
            target=_run_job,
            args=(job.job_id, req, provider, target, workspace, job.cancel_token),
            daemon=True,
            name=f"pr-sentinel-{job.job_id}",
        )
        thread.start()
        return JSONResponse(status_code=202, content=jobs.snapshot(job.job_id))

    @app.get("/api/v1/jobs/{job_id}", dependencies=[Depends(require_api_auth)])
    def get_job(job_id: str) -> Any:
        snapshot = jobs.snapshot(job_id)
        if snapshot is None:
            return _error(404, "NOT_FOUND", f"unknown job_id {job_id!r}")
        return snapshot

    @app.post("/api/v1/jobs/{job_id}/cancel", dependencies=[Depends(require_api_auth)])
    def cancel_job(job_id: str) -> Any:
        snapshot = jobs.cancel(job_id)
        if snapshot is None:
            return _error(404, "NOT_FOUND", f"unknown job_id {job_id!r}")
        return snapshot

    @app.get("/api/v1/runs", dependencies=[Depends(require_api_auth)])
    def list_runs(limit: int = Query(default=50, ge=1, le=500)) -> dict[str, Any]:
        return {"runs": db.list_runs(limit=limit)}

    @app.get("/api/v1/runs/{run_id}", dependencies=[Depends(require_api_auth)])
    def get_run(run_id: str) -> Any:
        result = db.get_result(run_id)
        if result is None:
            return _error(404, "NOT_FOUND", f"unknown run_id {run_id!r}")
        return _result_payload(result)

    @app.get("/api/v1/runs/{run_id}/intelligence", dependencies=[Depends(require_api_auth)])
    def get_run_intelligence(run_id: str) -> Any:
        result = db.get_result(run_id)
        if result is None:
            return _error(404, "NOT_FOUND", f"unknown run_id {run_id!r}")
        data = _result_payload(result)
        return {
            "run_id": run_id,
            "risk_score": result.risk_score,
            "severity_distribution": result.severity_distribution,
            "agent_runs": data["agent_runs"],
            "investigations": data["investigations"],
            "fix_proposals": data["fix_proposals"],
            "regression_analysis": data["regression_analysis"],
            "memory_applied": result.memory_applied,
            "metrics": data["metrics"],
        }

    @app.get("/api/v1/runs/{run_id}/files", dependencies=[Depends(require_api_auth)])
    def get_run_files(run_id: str, status: str = Query(default="")) -> Any:
        result = db.get_result(run_id)
        if result is None:
            return _error(404, "NOT_FOUND", f"unknown run_id {run_id!r}")
        files = result.file_statuses
        if status:
            files = [f for f in files if f.status.value == status.upper()]
        return {"run_id": run_id, "count": len(files), "files": [f.model_dump(mode="json") for f in files]}

    @app.get("/api/v1/runs/{run_id}/findings", dependencies=[Depends(require_api_auth)])
    def get_run_findings(
        run_id: str,
        severity: str = Query(default=""),
        provenance: str = Query(default=""),
    ) -> Any:
        result = db.get_result(run_id)
        if result is None:
            return _error(404, "NOT_FOUND", f"unknown run_id {run_id!r}")
        findings = result.findings
        if severity:
            findings = [f for f in findings if f.severity == severity.lower()]
        if provenance:
            findings = [f for f in findings if f.provenance.value == provenance]
        return {"run_id": run_id, "count": len(findings), "findings": [f.model_dump(mode="json") for f in findings]}

    @app.get("/api/v1/runs/{run_id}/export", dependencies=[Depends(require_api_auth)])
    def export_run(run_id: str, format: str = Query(default="json")) -> Response:
        result = db.get_result(run_id)
        if result is None:
            return _error(404, "NOT_FOUND", f"unknown run_id {run_id!r}")
        fmt = format.lower()
        if fmt == "json":
            return PlainTextResponse(export_json(result), media_type="application/json")
        if fmt == "markdown":
            return PlainTextResponse(export_markdown(result), media_type="text/markdown")
        if fmt == "sarif":
            return PlainTextResponse(export_sarif(result), media_type="application/sarif+json")
        if fmt == "codeclimate":
            return PlainTextResponse(export_gitlab_code_climate(result), media_type="application/json")
        return _error(400, "UNSUPPORTED_FORMAT", f"unsupported export format {fmt!r}")

    @app.post("/api/v1/findings/{finding_id}/feedback", dependencies=[Depends(require_api_auth)])
    def post_feedback(finding_id: str, req: FeedbackRequest, run_id: str = Query(default="")) -> Any:
        if req.verdict not in ("valid", "false_positive", "wont_fix", "duplicate"):
            return _error(400, "INVALID_VERDICT", "verdict must be valid|false_positive|wont_fix|duplicate")
        if not run_id:
            return _error(400, "INVALID_REQUEST", "run_id query parameter is required")
        if not db.run_exists(run_id):
            return _error(404, "NOT_FOUND", f"unknown run_id {run_id!r}")
        if not db.run_has_finding(run_id, finding_id):
            return _error(404, "NOT_FOUND", f"finding {finding_id!r} is not part of run {run_id!r}")
        fid = db.record_feedback(run_id, finding_id, req.verdict, req.note)
        if cfg.intelligence.memory_enabled:
            try:
                record_feedback_memory(
                    db,
                    run_id,
                    finding_id,
                    req.verdict,
                    req.note,
                    ttl_days=cfg.intelligence.memory_ttl_days,
                )
            except Exception:
                logger.warning("failed to record feedback memory")
        return {"feedback_id": fid, "finding_id": finding_id, "verdict": req.verdict}

    @app.post("/api/v1/runs/{run_id}/fixes/{proposal_id}/apply", dependencies=[Depends(require_api_auth)])
    def apply_fix(run_id: str, proposal_id: str, req: FixApplyRequest) -> Any:
        if not req.approved:
            return _error(403, "APPROVAL_REQUIRED", "fix application requires explicit human approval")
        result = db.get_result(run_id)
        if result is None:
            return _error(404, "NOT_FOUND", f"unknown run_id {run_id!r}")
        index = next(
            (i for i, p in enumerate(result.fix_proposals) if p.proposal_id == proposal_id),
            None,
        )
        if index is None:
            return _error(404, "NOT_FOUND", f"unknown fix proposal {proposal_id!r}")
        if not req.workspace_path.strip():
            return _error(400, "INVALID_REQUEST", "workspace_path is required to apply a fix")
        workspace = Path(req.workspace_path).resolve()
        if not workspace.is_dir():
            return _error(400, "INVALID_REQUEST", "workspace_path is not an existing directory")
        try:
            applied: FixProposal = apply_fix_proposal(
                result.fix_proposals[index],
                workspace=workspace,
                approved=True,
                approved_by=req.approved_by or "human",
            )
        except SecurityPolicyError as exc:
            return _error(400, "SECURITY_POLICY", redact_secrets(str(exc))[:300])
        proposals = list(result.fix_proposals)
        proposals[index] = applied
        updated = result.model_copy(update={"fix_proposals": proposals})
        db.save_final_result(updated)
        if cfg.intelligence.memory_enabled:
            finding = next((f for f in result.findings if f.finding_id == applied.finding_id), None)
            repo_key = db.get_run_memory_key(run_id)
            if finding is not None and repo_key:
                try:
                    record_accepted_fix_memory(
                        db,
                        repo_key,
                        finding_id=finding.finding_id,
                        file_path=finding.file_path,
                        title=finding.title,
                        summary=applied.explanation or finding.suggested_remediation,
                        fingerprint=finding_fingerprint(finding),
                        source_run_id=run_id,
                        evidence_snippet=finding.evidence_snippet,
                        ttl_days=cfg.intelligence.memory_ttl_days,
                    )
                except Exception:
                    logger.warning("failed to record accepted fix memory")
        return {"proposal": _result_payload(updated)["fix_proposals"][index]}

    @app.get("/api/v1/memory", dependencies=[Depends(require_api_auth)])
    def list_memory(
        repo_key: str = Query(default=""),
        kind: str = Query(default=""),
        limit: int = Query(default=100, ge=1, le=500),
    ) -> Any:
        key = repo_key.strip()
        if not key:
            return _error(400, "INVALID_REQUEST", "repo_key query parameter is required")
        entries = db.list_memory(key, kind=kind.strip() or None, limit=limit)
        return {"repo_key": key, "count": len(entries), "entries": [e.model_dump(mode="json") for e in entries]}

    @app.delete("/api/v1/memory", dependencies=[Depends(require_api_auth)])
    def delete_memory(
        repo_key: str = Query(default=""),
        memory_id: str = Query(default=""),
    ) -> Any:
        key = repo_key.strip()
        if not key:
            return _error(400, "INVALID_REQUEST", "repo_key query parameter is required")
        if memory_id:
            if not db.delete_memory(key, memory_id):
                return _error(404, "NOT_FOUND", f"unknown memory_id {memory_id!r} for this repository")
            return {"deleted": 1, "memory_id": memory_id, "repo_key": key}
        count = db.delete_repo_memory(key)
        return {"deleted": count, "repo_key": key}

    @app.post("/api/v1/memory/conventions", dependencies=[Depends(require_api_auth)])
    def save_convention(req: ConventionRequest) -> Any:
        key = req.repo_key.strip()
        text = req.conventions.strip()
        if not key:
            return _error(400, "INVALID_REQUEST", "repo_key is required")
        if not text or len(text) > 4_000:
            return _error(400, "INVALID_REQUEST", "conventions must be 1..4000 characters")
        memory_id = db.record_memory(
            key,
            "convention",
            title="Repository conventions",
            summary=text,
            ttl_days=cfg.intelligence.memory_ttl_days,
        )
        return {"memory_id": memory_id, "repo_key": key}

    @app.delete("/api/v1/runs/{run_id}", dependencies=[Depends(require_api_auth)])
    def delete_run(run_id: str) -> Any:
        if not db.delete_run(run_id):
            return _error(404, "NOT_FOUND", f"unknown run_id {run_id!r}")
        return {"deleted": run_id}

    # ---- Intelligent Auto-Fix Engine routes -----------------------------
    def _autofix_engine(provider_override: str | None = None) -> AutoFixEngine:
        return AutoFixEngine(
            model_provider=provider_builder(cfg, provider_override),
            store=db,
            config=cfg.autofix,
            offline=cfg.offline,
            provider_timeout_s=cfg.limits.provider_timeout_s,
            max_retries=cfg.limits.max_retries,
        )

    @app.get("/api/v1/fixes/metrics", dependencies=[Depends(require_api_auth)])
    def get_fix_metrics(run_id: str = Query(default="")) -> dict[str, Any]:
        return _autofix_engine().metrics(run_id=run_id or None).model_dump(mode="json")

    @app.get("/api/v1/fixes", dependencies=[Depends(require_api_auth)])
    def list_fixes(
        run_id: str = Query(default=""),
        severity: str = Query(default=""),
        language: str = Query(default=""),
        status: str = Query(default=""),
        risk_level: str = Query(default=""),
        limit: int = Query(default=200, ge=1, le=500),
    ) -> dict[str, Any]:
        items = db.list_fix_proposals(
            run_id=run_id or None,
            severity=severity or None,
            language=language or None,
            status=status or None,
            risk_level=risk_level or None,
            limit=limit,
        )
        return {"count": len(items), "fixes": [p.model_dump(mode="json") for p in items]}

    @app.get("/api/v1/fixes/{fix_id}", dependencies=[Depends(require_api_auth)])
    def get_fix(fix_id: str) -> Any:
        try:
            return _autofix_engine().preview_fix(fix_id)
        except AutoFixError as exc:
            return _error(404, "NOT_FOUND", redact_secrets(str(exc))[:300])

    @app.get("/api/v1/fixes/{fix_id}/preview", dependencies=[Depends(require_api_auth)])
    def preview_fix(fix_id: str) -> Any:
        try:
            return _autofix_engine().preview_fix(fix_id)
        except AutoFixError as exc:
            return _error(404, "NOT_FOUND", redact_secrets(str(exc))[:300])

    @app.post("/api/v1/fixes/generate", dependencies=[Depends(require_api_auth)], status_code=201)
    def generate_fixes(req: GenerateFixRequest) -> Any:
        run = db.get_result(req.run_id)
        if run is None:
            return _error(404, "NOT_FOUND", f"unknown run_id {req.run_id!r}")
        workspace = Path(req.workspace_path).resolve()
        if not workspace.is_dir():
            return _error(400, "INVALID_WORKSPACE", "workspace directory not found")
        targets = run.findings
        if req.finding_id:
            targets = [f for f in targets if f.finding_id == req.finding_id]
        elif req.finding_ids:
            wanted = set(req.finding_ids)
            targets = [f for f in targets if f.finding_id in wanted]
        if not targets:
            return _error(404, "FINDING_NOT_FOUND", "no matching findings found in run")

        engine = _autofix_engine(req.model_provider)
        try:
            if len(targets) == 1:
                prop = engine.generate_fix(
                    req.run_id,
                    targets[0],
                    workspace,
                    regenerate=req.regenerate,
                    feedback=req.feedback,
                    allow_protected=req.allow_protected,
                    actor=req.actor,
                )
                return {"fixes": [prop.model_dump(mode="json")], "errors": []}
            props, errs = engine.generate_fixes_concurrent(req.run_id, targets, workspace, actor=req.actor)
            return {"fixes": [p.model_dump(mode="json") for p in props], "errors": errs}
        except SecurityPolicyError as exc:
            return _error(403, "SECURITY_POLICY_ERROR", redact_secrets(str(exc))[:300])
        except AutoFixError as exc:
            return _error(400, "AUTOFIX_ERROR", redact_secrets(str(exc))[:300])

    @app.post("/api/v1/fixes/{fix_id}/validate", dependencies=[Depends(require_api_auth)])
    def validate_fix(fix_id: str, req: ValidateFixRequest) -> Any:
        workspace = Path(req.workspace_path).resolve()
        if not workspace.is_dir():
            return _error(400, "INVALID_WORKSPACE", "workspace directory not found")
        try:
            prop = _autofix_engine().validate_fix(
                fix_id,
                workspace,
                test_command=req.test_command,
                allow_protected=req.allow_protected,
                actor=req.actor,
            )
            return prop.model_dump(mode="json")
        except AutoFixError as exc:
            msg = redact_secrets(str(exc))[:300]
            return _error(404 if "unknown fix_id" in msg else 400, "AUTOFIX_ERROR", msg)

    @app.post("/api/v1/fixes/{fix_id}/apply", dependencies=[Depends(require_api_auth)])
    def apply_autofix(fix_id: str, req: ApplyFixRequest) -> Any:
        workspace = Path(req.workspace_path).resolve()
        if not workspace.is_dir():
            return _error(400, "INVALID_WORKSPACE", "workspace directory not found")
        try:
            prop = _autofix_engine().apply_fix(
                fix_id,
                workspace,
                approved=req.approved,
                allow_protected=req.allow_protected,
                require_validated=req.require_validated,
                actor=req.actor,
            )
            return prop.model_dump(mode="json")
        except SecurityPolicyError as exc:
            return _error(403, "APPROVAL_OR_POLICY_REQUIRED", redact_secrets(str(exc))[:300])
        except AutoFixError as exc:
            msg = redact_secrets(str(exc))[:300]
            return _error(404 if "unknown fix_id" in msg else 409, "AUTOFIX_ERROR", msg)

    @app.post("/api/v1/fixes/{fix_id}/reject", dependencies=[Depends(require_api_auth)])
    def reject_fix(fix_id: str, req: RejectFixRequest) -> Any:
        try:
            prop = _autofix_engine().reject_fix(fix_id, reason=req.reason, actor=req.actor)
            return prop.model_dump(mode="json")
        except AutoFixError as exc:
            return _error(404, "NOT_FOUND", redact_secrets(str(exc))[:300])

    @app.post("/api/v1/fixes/{fix_id}/regenerate", dependencies=[Depends(require_api_auth)])
    def regenerate_fix(fix_id: str, req: RegenerateFixRequest) -> Any:
        workspace = Path(req.workspace_path).resolve()
        if not workspace.is_dir():
            return _error(400, "INVALID_WORKSPACE", "workspace directory not found")
        try:
            prop = _autofix_engine(req.model_provider).regenerate_fix(
                fix_id, workspace, feedback=req.feedback, actor=req.actor
            )
            return prop.model_dump(mode="json")
        except SecurityPolicyError as exc:
            return _error(403, "SECURITY_POLICY_ERROR", redact_secrets(str(exc))[:300])
        except AutoFixError as exc:
            msg = redact_secrets(str(exc))[:300]
            return _error(404 if "unknown fix_id" in msg else 400, "AUTOFIX_ERROR", msg)

    # ---- Phase 5: Autonomous Repository Intelligence routes -------------
    def _build_coordinator(provider_override: str | None = None) -> CoordinatorAgent:
        fast_name = provider_override or cfg.autonomous.fast_model_provider or cfg.model_provider
        reas_name = provider_override or cfg.autonomous.reasoning_model_provider or fast_name
        fast_prov = provider_builder(cfg, fast_name)
        reas_prov = provider_builder(cfg, reas_name)
        return CoordinatorAgent(
            store=db,
            fast_provider=fast_prov,
            reasoning_provider=reas_prov,
            autonomous_config=cfg.autonomous,
            limits=cfg.limits,
            policy=cfg.policy,
            autofix_config=cfg.autofix,
            offline=cfg.offline,
        )

    @app.post("/api/v1/autonomous/webhooks/github")
    async def autonomous_webhook_github(
        request: Request,
        x_github_event: str = Header(default="push"),
        x_github_delivery: str = Header(default=""),
        x_hub_signature_256: str = Header(default=""),
    ) -> Response:
        raw = await _read_limited_body(request, MAX_WEBHOOK_BYTES)
        secret = cfg.github_webhook_secret.get_secret_value()
        if not verify_github_webhook_signature(raw, x_hub_signature_256, secret):
            return _error(401, "INVALID_SIGNATURE", "missing or invalid GitHub webhook signature")
        payload = _decode_json_object(raw)
        if payload is None:
            return _error(400, "INVALID_PAYLOAD", "GitHub webhook payload must be a JSON object")
        monitor = RepositoryMonitor(db, webhook_secret=secret)
        try:
            event, is_dup = monitor.parse_github_event(
                event_name=x_github_event,
                delivery_id=x_github_delivery,
                payload=payload,
                raw_body=raw,
                signature_header=x_hub_signature_256,
                verify_signature=False,
            )
        except SecurityPolicyError as exc:
            return _error(401, "INVALID_SIGNATURE", redact_secrets(str(exc))[:300])
        if is_dup:
            return JSONResponse(status_code=200, content={"accepted": False, "duplicate": True})
        if event is None:
            return _error(500, "INTERNAL_ERROR", "webhook event could not be parsed")
        return JSONResponse(
            status_code=202,
            content={"accepted": True, "duplicate": False, "event": event.model_dump(mode="json")},
        )

    @app.post("/api/v1/autonomous/index", dependencies=[Depends(require_api_auth)])
    def autonomous_index(req: IndexRepoRequest) -> Any:
        ws = Path(req.workspace_path).resolve()
        if not ws.is_dir():
            return _error(400, "INVALID_WORKSPACE", "workspace directory not found")
        idx = RepositoryIntelligenceEngine(
            db,
            max_files=cfg.autonomous.max_index_files,
            max_file_bytes=cfg.autonomous.max_index_file_bytes,
        )
        try:
            snap = idx.index_repository(req.repo_id, ws)
            return snap.model_dump(mode="json")
        except SecurityPolicyError as exc:
            return _error(403, "SECURITY_POLICY_ERROR", redact_secrets(str(exc))[:300])

    @app.get("/api/v1/autonomous/index/{repo_id:path}/summary", dependencies=[Depends(require_api_auth)])
    def autonomous_index_summary(repo_id: str) -> dict[str, Any]:
        idx = RepositoryIntelligenceEngine(db)
        return idx.summarize_index(repo_id).model_dump(mode="json")

    @app.get("/api/v1/autonomous/index/{repo_id:path}/search", dependencies=[Depends(require_api_auth)])
    def autonomous_index_search(
        repo_id: str,
        q: str = Query(min_length=1),
        top_k: int = Query(default=8, ge=1, le=50),
    ) -> dict[str, Any]:
        idx = RepositoryIntelligenceEngine(db)
        hits = idx.search(repo_id, q, top_k=top_k)
        return {"repo_id": repo_id, "query": q, "hits": [h.model_dump(mode="json") for h in hits]}

    @app.post("/api/v1/autonomous/workflows/run", dependencies=[Depends(require_api_auth)], status_code=201)
    def autonomous_run_workflow(req: RunAutonomousRequest) -> Any:
        adapter = LocalGitAdapter()
        if req.patch_path:
            target = ReviewTarget(repo_ref=req.repo_id or Path(req.patch_path).stem, patch_file=Path(req.patch_path))
            ws: Path | None = None
            repo_id = req.repo_id or Path(req.patch_path).stem
        else:
            ws = Path(req.local_repo_path).resolve()
            if not ws.is_dir():
                return _error(400, "INVALID_WORKSPACE", "workspace directory not found")
            repo_id = req.repo_id or ws.name
            target = ReviewTarget(repo_ref=repo_id, local_path=ws, base_ref=req.base_ref, head_ref=req.head_ref)
        try:
            ev_type = RepoEventType(req.event_type)
        except ValueError:
            ev_type = RepoEventType.MANUAL_SCAN
        try:
            diff = adapter.fetch_diff(target)
            event = RepoEvent(
                event_id="manual-" + uuid.uuid4().hex[:12],
                provider="local",
                repo_id=repo_id,
                event_type=ev_type,
                pr_number=req.pr_number,
                base_ref=req.base_ref,
                head_ref=req.head_ref,
                before_sha=diff.change.base_sha,
                after_sha=diff.change.head_sha,
                summary=f"Manual autonomous workflow on {repo_id}",
            )
            db.save_autonomous_event(event, status="PROCESSED")
            coord = _build_coordinator(req.model_provider)
            res = coord.execute_workflow(
                event=event,
                diff=diff,
                workspace=ws,
                generate_fixes=req.generate_fixes,
                run_regression_tests=req.run_regression_tests,
            )
            return res.model_dump(mode="json")
        except SecurityPolicyError as exc:
            return _error(403, "SECURITY_POLICY_ERROR", redact_secrets(str(exc))[:300])
        except AutonomousError as exc:
            return _error(400, "AUTONOMOUS_ERROR", redact_secrets(str(exc))[:300])
        except SentinelError as exc:
            return _error(400, "WORKFLOW_FAILED", redact_secrets(str(exc))[:300])
        except Exception:
            logging.getLogger("pr_sentinel.server").exception("Unexpected error in autonomous workflow")
            return _error(500, "WORKFLOW_FAILED", "autonomous workflow encountered an unexpected error")

    @app.get("/api/v1/autonomous/workflows", dependencies=[Depends(require_api_auth)])
    def autonomous_list_workflows(repo_id: str = Query(default=""), limit: int = Query(default=50, ge=1, le=200)) -> dict[str, Any]:
        runs = db.list_agent_runs(repo_id=repo_id or None, limit=limit)
        return {"count": len(runs), "workflows": [r.model_dump(mode="json") for r in runs]}

    @app.get("/api/v1/autonomous/workflows/{workflow_id}", dependencies=[Depends(require_api_auth)])
    def autonomous_get_workflow(workflow_id: str) -> Any:
        run = db.get_agent_run(workflow_id)
        if run is None:
            return _error(404, "NOT_FOUND", f"unknown workflow_id {workflow_id!r}")
        return run.model_dump(mode="json")

    @app.get("/api/v1/autonomous/recommendations", dependencies=[Depends(require_api_auth)])
    def autonomous_recommendations(
        repo_id: str = Query(default=""),
        severity: str = Query(default=""),
        limit: int = Query(default=100, ge=1, le=500),
    ) -> dict[str, Any]:
        items = db.list_recommendations(repo_id=repo_id or None, severity=severity or None, limit=limit)
        return {"count": len(items), "recommendations": [r.model_dump(mode="json") for r in items]}

    @app.get("/api/v1/autonomous/events", dependencies=[Depends(require_api_auth)])
    def autonomous_events(repo_id: str = Query(default=""), limit: int = Query(default=100, ge=1, le=500)) -> dict[str, Any]:
        events = db.list_autonomous_events(repo_id=repo_id or None, limit=limit)
        return {"count": len(events), "events": events}

    @app.get("/api/v1/autonomous/metrics", dependencies=[Depends(require_api_auth)])
    def autonomous_metrics(repo_id: str = Query(default="")) -> dict[str, Any]:
        return db.get_autonomous_metrics(repo_id=repo_id or None).model_dump(mode="json")

    if STATIC_DIR.is_dir():
        assets_dir = STATIC_DIR / "assets"
        if assets_dir.is_dir():
            app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="assets")

        @app.get("/{full_path:path}")
        def serve_spa(full_path: str) -> Response:
            if full_path.startswith("api/"):
                return _error(404, "NOT_FOUND", "API route not found")
            index = STATIC_DIR / "index.html"
            if index.is_file():
                return FileResponse(str(index))
            return _error(404, "UI_NOT_BUILT", "Web UI not built yet; run `npm run build` in web/")

    return app
