"""In-memory bounded job registry for asynchronous review runs with cancellation and progress."""

from __future__ import annotations

import threading
import uuid
from dataclasses import dataclass, field
from typing import Any

from pr_sentinel.agents.base import CancellationToken
from pr_sentinel.core.models import utc_now_iso


@dataclass
class JobRecord:
    job_id: str
    status: str = "PENDING"
    stage: str = "queued"
    percent: float = 0.0
    detail: str = ""
    run_id: str | None = None
    error: str = ""
    created_at: str = field(default_factory=utc_now_iso)
    updated_at: str = field(default_factory=utc_now_iso)
    cancel_token: CancellationToken = field(default_factory=CancellationToken)


class JobRegistry:
    """Thread-safe job state store. Jobs are local to this server process."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._jobs: dict[str, JobRecord] = {}

    def create(self) -> JobRecord:
        with self._lock:
            job = JobRecord(job_id="job-" + uuid.uuid4().hex[:12])
            self._jobs[job.job_id] = job
            return job

    def get(self, job_id: str) -> JobRecord | None:
        with self._lock:
            return self._jobs.get(job_id)

    def set_status(self, job_id: str, status: str, *, detail: str = "", run_id: str | None = None, error: str = "") -> None:
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None:
                return
            job.status = status
            job.updated_at = utc_now_iso()
            if detail:
                job.detail = detail[:500]
            if run_id is not None:
                job.run_id = run_id
            if error:
                job.error = error[:500]

    def update_progress(self, job_id: str, event: dict[str, Any]) -> None:
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None:
                return
            if job.status == "PENDING":
                job.status = "RUNNING"
            stage = event.get("stage")
            if isinstance(stage, str):
                job.stage = stage[:80]
            percent = event.get("percent")
            if isinstance(percent, (int, float)):
                job.percent = max(0.0, min(100.0, float(percent)))
            detail = event.get("detail")
            if isinstance(detail, str):
                job.detail = detail[:300]
            job.updated_at = utc_now_iso()

    def cancel(self, job_id: str) -> dict[str, Any] | None:
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None:
                return None
            if job.status in ("PENDING", "RUNNING"):
                job.cancel_token.cancel()
                job.status = "CANCELLING"
                job.stage = "cancelling"
                job.detail = "cancellation requested"
                job.updated_at = utc_now_iso()
            return self._snapshot_locked(job)

    def snapshot(self, job_id: str) -> dict[str, Any] | None:
        with self._lock:
            job = self._jobs.get(job_id)
            return self._snapshot_locked(job) if job is not None else None

    @staticmethod
    def _snapshot_locked(job: JobRecord) -> dict[str, Any]:
        return {
            "job_id": job.job_id,
            "status": job.status,
            "stage": job.stage,
            "percent": job.percent,
            "detail": job.detail,
            "run_id": job.run_id,
            "error": job.error,
            "created_at": job.created_at,
            "updated_at": job.updated_at,
        }
