"""FastAPI self-hosted server exposing review runs, completeness ledger, webhooks, and SPA."""

from __future__ import annotations

import hmac
import ipaddress
import json
import logging
import uuid
from pathlib import Path
from typing import Any

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from starlette.exceptions import HTTPException as StarletteHTTPException

from pr_sentinel import __version__
from pr_sentinel.config import SentinelConfig, load_config
from pr_sentinel.core.engine import ReviewEngine
from pr_sentinel.core.redaction import redact_secrets
from pr_sentinel.errors import SentinelError
from pr_sentinel.exporters.json_export import export_json
from pr_sentinel.exporters.markdown import export_markdown
from pr_sentinel.exporters.sarif import export_gitlab_code_climate, export_sarif
from pr_sentinel.providers.git.base import ReviewTarget
from pr_sentinel.providers.git.bitbucket import verify_bitbucket_webhook_signature
from pr_sentinel.providers.git.github import verify_github_webhook_signature
from pr_sentinel.providers.git.gitlab import verify_gitlab_webhook_token
from pr_sentinel.providers.git.local import LocalGitAdapter
from pr_sentinel.providers.llm.base import ModelProvider
from pr_sentinel.providers.llm.mock import MockModelProvider
from pr_sentinel.providers.llm.ollama import OllamaModelProvider
from pr_sentinel.providers.llm.openai_compat import OpenAICompatibleProvider
from pr_sentinel.security.scanners import GitleaksAdapter, OpengrepAdapter, OsvScannerAdapter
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


def _build_model_provider(config: SentinelConfig, override: str | None = None) -> ModelProvider:
    name = override or config.model_provider
    if name == "mock":
        return MockModelProvider()
    if name == "ollama":
        return OllamaModelProvider(
            base_url=config.ollama_base_url,
            model_name=config.model_name,
        )
    if name == "openai_compat":
        return OpenAICompatibleProvider(
            base_url=config.openai_compat_base_url,
            model_name=config.model_name,
            api_key=config.openai_compat_api_key.get_secret_value(),
        )
    raise HTTPException(status_code=400, detail=f"unsupported model_provider: {name!r}")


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


def create_app(config: SentinelConfig | None = None, store: SQLiteCheckpointStore | None = None) -> FastAPI:
    cfg = config or load_config()
    db = store or SQLiteCheckpointStore(cfg.db_path)

    app = FastAPI(title="PR Sentinel", version=__version__, docs_url="/api/docs")
    app.state.config = cfg
    app.state.store = db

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
        model = _build_model_provider(cfg)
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
        if x_github_delivery and not db.record_webhook_delivery(x_github_delivery, "github"):
            return JSONResponse(status_code=200, content={"accepted": False, "duplicate": True})
        payload = _decode_json_object(body)
        if payload is None:
            return _error(400, "INVALID_PAYLOAD", "GitHub webhook payload must be a JSON object")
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

    @app.post("/api/v1/runs", dependencies=[Depends(require_api_auth)], status_code=201)
    def trigger_local_run(req: TriggerLocalRunRequest) -> Any:
        adapter = LocalGitAdapter()
        provider = _build_model_provider(cfg, req.model_provider)
        if req.patch_path:
            target = ReviewTarget(repo_ref=Path(req.patch_path).stem, patch_file=Path(req.patch_path))
            workspace = None
        else:
            repo_path = Path(req.local_repo_path or ".").resolve()
            if not repo_path.is_dir():
                return _error(400, "INVALID_REQUEST", "local_repo_path is not an existing directory")
            target = ReviewTarget(
                repo_ref=repo_path.name,
                local_path=repo_path,
                base_ref=req.base_ref,
                head_ref=req.head_ref,
            )
            workspace = repo_path
        try:
            diff = adapter.fetch_diff(target)
            engine = ReviewEngine(
                model_provider=provider,
                limits=cfg.limits,
                policy=cfg.policy,
                checkpoint_store=db,
                offline=cfg.offline,
                retention_days=cfg.retention_days,
            )
            result = engine.review(diff, workspace=workspace, scanners_only=req.scanners_only)
            return result.model_dump(mode="json")
        except SentinelError as exc:
            return _error(400, exc.code, redact_secrets(str(exc))[:300], retryable=exc.retryable)
        except Exception:
            logger.exception("review run failed unexpectedly")
            return _error(500, "INTERNAL_ERROR", "review run failed due to an internal error")

    @app.get("/api/v1/runs", dependencies=[Depends(require_api_auth)])
    def list_runs(limit: int = Query(default=50, ge=1, le=500)) -> dict[str, Any]:
        return {"runs": db.list_runs(limit=limit)}

    @app.get("/api/v1/runs/{run_id}", dependencies=[Depends(require_api_auth)])
    def get_run(run_id: str) -> Any:
        result = db.get_result(run_id)
        if result is None:
            return _error(404, "NOT_FOUND", f"unknown run_id {run_id!r}")
        return result.model_dump(mode="json")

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
        return {"feedback_id": fid, "finding_id": finding_id, "verdict": req.verdict}

    @app.delete("/api/v1/runs/{run_id}", dependencies=[Depends(require_api_auth)])
    def delete_run(run_id: str) -> Any:
        if not db.delete_run(run_id):
            return _error(404, "NOT_FOUND", f"unknown run_id {run_id!r}")
        return {"deleted": run_id}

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
