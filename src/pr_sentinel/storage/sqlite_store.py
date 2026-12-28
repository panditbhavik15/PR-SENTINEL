"""SQLite WAL checkpoint store supporting resumable runs, ledger inspection, and purge."""

from __future__ import annotations

import json
import sqlite3
import threading
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from pr_sentinel.core.models import (
    BatchExecutionRecord,
    FileStatusEntry,
    RejectedFinding,
    ReviewFinding,
    ReviewMemoryEntry,
    ReviewResult,
    ScannerExecutionRecord,
    utc_now_iso,
)
from pr_sentinel.core.redaction import redact_secrets, redact_value
from pr_sentinel.storage.migrations import apply_migrations


class SQLiteCheckpointStore:
    """Durable zero-daemon store for P0 CLI, CI resumes, and local FastAPI server.

    A single connection may be shared by FastAPI worker threads; all connection access is
    serialized with an RLock so concurrent requests cannot interleave transactions.
    """

    def __init__(self, db_path: Path | str) -> None:
        self.db_path = Path(db_path)
        if str(self.db_path) != ":memory:":
            self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._lock = threading.RLock()
        self._conn.execute("PRAGMA journal_mode = WAL;")
        self._conn.execute("PRAGMA busy_timeout = 5000;")
        self.schema_version = apply_migrations(self._conn)

    def close(self) -> None:
        with self._lock:
            self._conn.close()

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
    ) -> None:
        expires = (datetime.now(UTC) + timedelta(days=retention_days)).isoformat()
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO review_runs (
                    run_id, idempotency_key, provider, repo_ref, pr_number, base_sha, head_sha,
                    diff_sha256, status, partial, model_provider, model_name, started_at, expires_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'RUNNING', 0, ?, ?, ?, ?)
                ON CONFLICT(run_id) DO UPDATE SET
                    status='RUNNING',
                    partial=0,
                    result_json=NULL,
                    finished_at=NULL,
                    idempotency_key=excluded.idempotency_key,
                    provider=excluded.provider,
                    repo_ref=excluded.repo_ref,
                    pr_number=excluded.pr_number,
                    base_sha=excluded.base_sha,
                    head_sha=excluded.head_sha,
                    diff_sha256=excluded.diff_sha256,
                    model_provider=excluded.model_provider,
                    model_name=excluded.model_name,
                    expires_at=excluded.expires_at
                """,
                (
                    run_id,
                    idempotency_key,
                    provider,
                    repo_ref,
                    pr_number,
                    base_sha,
                    head_sha,
                    diff_sha256,
                    model_provider,
                    model_name,
                    utc_now_iso(),
                    expires,
                ),
            )
            self._conn.commit()

    def _save_file_statuses_locked(self, run_id: str, entries: list[FileStatusEntry]) -> None:
        self._conn.executemany(
            """
            INSERT INTO file_statuses (
                run_id, file_path, status, classification, reason_code, reason_detail, entry_json, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(run_id, file_path) DO UPDATE SET
                status=excluded.status,
                classification=excluded.classification,
                reason_code=excluded.reason_code,
                reason_detail=excluded.reason_detail,
                entry_json=excluded.entry_json,
                updated_at=excluded.updated_at
            """,
            [
                (
                    run_id,
                    e.file_path,
                    e.status.value,
                    e.classification.value,
                    e.reason_code,
                    e.reason_detail,
                    e.model_dump_json(),
                    e.updated_at,
                )
                for e in entries
            ],
        )

    def save_file_statuses(self, run_id: str, entries: list[FileStatusEntry]) -> None:
        with self._lock:
            self._save_file_statuses_locked(run_id, entries)
            self._conn.commit()

    def save_batch_result(
        self,
        run_id: str,
        record: BatchExecutionRecord,
        raw_findings: list[ReviewFinding],
    ) -> None:
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO review_batches (
                    batch_id, run_id, group_id, batch_kind, input_hash, status, attempts,
                    tokens_in, tokens_out, latency_ms, error_code, error_detail, findings_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(run_id, batch_id) DO UPDATE SET
                    status=excluded.status,
                    attempts=excluded.attempts,
                    tokens_in=excluded.tokens_in,
                    tokens_out=excluded.tokens_out,
                    latency_ms=excluded.latency_ms,
                    error_code=excluded.error_code,
                    error_detail=excluded.error_detail,
                    findings_json=excluded.findings_json
                """,
                (
                    record.batch_id,
                    run_id,
                    record.group_id,
                    record.batch_kind,
                    record.input_hash,
                    record.status,
                    record.attempts,
                    record.tokens_in,
                    record.tokens_out,
                    record.latency_ms,
                    record.error_code,
                    record.error_detail,
                    json.dumps([f.model_dump(mode="json") for f in raw_findings]),
                ),
            )
            self._conn.commit()

    def load_completed_batches(self, run_id: str) -> dict[str, tuple[str, list[ReviewFinding]]]:
        """Return `{batch_id: (input_hash, raw_findings)}` for already-SUCCEEDED batches."""
        with self._lock:
            rows = self._conn.execute(
                "SELECT batch_id, input_hash, findings_json FROM review_batches WHERE run_id=? AND status='SUCCEEDED'",
                (run_id,),
            ).fetchall()
        out: dict[str, tuple[str, list[ReviewFinding]]] = {}
        for row in rows:
            try:
                raw_list = json.loads(row["findings_json"] or "[]")
                findings = [ReviewFinding.model_validate(item) for item in raw_list]
            except (TypeError, ValueError):
                continue
            out[str(row["batch_id"])] = (str(row["input_hash"]), findings)
        return out

    def save_final_result(self, result: ReviewResult) -> None:
        with self._lock:
            with self._conn:
                self._conn.execute("DELETE FROM findings WHERE run_id=?", (result.run_id,))
                self._conn.execute("DELETE FROM rejected_findings WHERE run_id=?", (result.run_id,))
                self._conn.execute("DELETE FROM scanner_executions WHERE run_id=?", (result.run_id,))
                self._conn.executemany(
                    """
                    INSERT INTO findings (finding_id, run_id, file_path, line_start, severity, provenance, finding_json)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    [
                        (
                            f.finding_id,
                            result.run_id,
                            f.file_path,
                            f.line_start,
                            f.severity,
                            f.provenance.value,
                            f.model_dump_json(),
                        )
                        for f in result.findings
                    ],
                )
                self._conn.executemany(
                    "INSERT INTO rejected_findings (rejection_id, run_id, reason, rejection_json) VALUES (?, ?, ?, ?)",
                    [(r.rejection_id, result.run_id, r.reason, r.model_dump_json()) for r in result.rejected_findings],
                )
                self._conn.executemany(
                    "INSERT INTO scanner_executions (run_id, tool_name, status, record_json) VALUES (?, ?, ?, ?)",
                    [(result.run_id, s.tool_name, s.status, s.model_dump_json()) for s in result.scanner_executions],
                )
                self._conn.execute(
                    """
                    UPDATE review_runs
                    SET status=?, partial=?, result_json=?, finished_at=?, risk_score=?
                    WHERE run_id=?
                    """,
                    (
                        result.status,
                        1 if result.partial else 0,
                        result.model_dump_json(),
                        result.finished_at or utc_now_iso(),
                        result.risk_score,
                        result.run_id,
                    ),
                )
                self._save_file_statuses_locked(result.run_id, result.file_statuses)

    def get_result(self, run_id: str) -> ReviewResult | None:
        with self._lock:
            row = self._conn.execute("SELECT result_json FROM review_runs WHERE run_id=?", (run_id,)).fetchone()
        if row is None or not row["result_json"]:
            return None
        try:
            return ReviewResult.model_validate_json(str(row["result_json"]))
        except ValueError:
            return None

    def run_exists(self, run_id: str) -> bool:
        with self._lock:
            row = self._conn.execute("SELECT 1 FROM review_runs WHERE run_id=?", (run_id,)).fetchone()
        return row is not None

    def run_has_finding(self, run_id: str, finding_id: str) -> bool:
        with self._lock:
            row = self._conn.execute(
                "SELECT 1 FROM findings WHERE run_id=? AND finding_id=?",
                (run_id, finding_id),
            ).fetchone()
        return row is not None

    def list_runs(self, *, limit: int = 50) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT run_id, provider, repo_ref, pr_number, head_sha, status, partial,
                       model_provider, model_name, started_at, finished_at, risk_score
                FROM review_runs
                ORDER BY started_at DESC
                LIMIT ?
                """,
                (max(1, min(500, limit)),),
            ).fetchall()
        return [dict(r) for r in rows]

    def record_webhook_delivery(self, delivery_id: str, provider: str) -> bool:
        """Return True if delivery is new; False if duplicate replay."""
        if not delivery_id:
            return True
        with self._lock:
            try:
                self._conn.execute(
                    "INSERT INTO webhook_deliveries (delivery_id, provider, received_at) VALUES (?, ?, ?)",
                    (delivery_id, provider, utc_now_iso()),
                )
                self._conn.commit()
                return True
            except sqlite3.IntegrityError:
                return False

    def record_feedback(self, run_id: str, finding_id: str, verdict: str, note: str = "") -> int:
        with self._lock:
            cur = self._conn.execute(
                "INSERT INTO finding_feedback (run_id, finding_id, verdict, note, created_at) VALUES (?, ?, ?, ?, ?)",
                (run_id, finding_id, verdict, note[:500], utc_now_iso()),
            )
            self._conn.commit()
            return int(cur.lastrowid or 0)

    def delete_run(self, run_id: str) -> bool:
        with self._lock:
            with self._conn:
                self._conn.execute("DELETE FROM finding_feedback WHERE run_id=?", (run_id,))
                cur = self._conn.execute("DELETE FROM review_runs WHERE run_id=?", (run_id,))
            return cur.rowcount > 0

    def purge_older_than(self, days: int) -> int:
        cutoff = (datetime.now(UTC) - timedelta(days=days)).isoformat()
        with self._lock:
            with self._conn:
                self._conn.execute(
                    "DELETE FROM finding_feedback WHERE run_id IN "
                    "(SELECT run_id FROM review_runs WHERE started_at < ?)",
                    (cutoff,),
                )
                cur = self._conn.execute("DELETE FROM review_runs WHERE started_at < ?", (cutoff,))
            return cur.rowcount

    def get_scanner_records(self, run_id: str) -> list[ScannerExecutionRecord]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT record_json FROM scanner_executions WHERE run_id=?", (run_id,)
            ).fetchall()
        return [ScannerExecutionRecord.model_validate_json(str(r["record_json"])) for r in rows]

    def get_rejected_findings(self, run_id: str) -> list[RejectedFinding]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT rejection_json FROM rejected_findings WHERE run_id=?", (run_id,)
            ).fetchall()
        return [RejectedFinding.model_validate_json(str(r["rejection_json"])) for r in rows]

    def get_run_memory_key(self, run_id: str) -> str | None:
        """Return the repository-scoped memory key for a stored run."""
        with self._lock:
            row = self._conn.execute(
                "SELECT provider, repo_ref FROM review_runs WHERE run_id=?", (run_id,)
            ).fetchone()
        if row is None:
            return None
        return f"{row['provider']}:{row['repo_ref']}"

    def _purge_expired_memory_locked(self) -> None:
        self._conn.execute(
            "DELETE FROM review_memory WHERE expires_at IS NOT NULL AND expires_at <= ?",
            (utc_now_iso(),),
        )

    def record_memory(
        self,
        repo_key: str,
        kind: str,
        *,
        fingerprint: str = "",
        file_path: str | None = None,
        category: str | None = None,
        title: str = "",
        summary: str = "",
        payload: dict[str, Any] | None = None,
        source_run_id: str | None = None,
        ttl_days: int = 90,
    ) -> str:
        """Store one redacted, repository-scoped memory record with an expiration time."""
        memory_id = "mem-" + uuid.uuid4().hex[:16]
        created = utc_now_iso()
        expires = (datetime.now(UTC) + timedelta(days=max(1, ttl_days))).isoformat()
        safe_payload = redact_value(payload or {})
        payload_text = json.dumps(safe_payload, sort_keys=True)[:4_000]
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO review_memory (
                    memory_id, repo_key, kind, fingerprint, file_path, category,
                    title, summary, payload_json, source_run_id, created_at, expires_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    memory_id,
                    repo_key[:300],
                    kind,
                    fingerprint[:200],
                    (redact_secrets(file_path)[:300] if file_path else None),
                    (category[:80] if category else None),
                    redact_secrets(title)[:200],
                    redact_secrets(summary)[:1_000],
                    payload_text,
                    source_run_id,
                    created,
                    expires,
                ),
            )
            self._conn.commit()
        return memory_id

    def list_memory(
        self, repo_key: str, *, kind: str | None = None, limit: int = 100
    ) -> list[ReviewMemoryEntry]:
        """List non-expired memory for exactly one repository."""
        with self._lock:
            self._purge_expired_memory_locked()
            if kind:
                rows = self._conn.execute(
                    """
                    SELECT memory_id, repo_key, kind, fingerprint, file_path, category,
                           title, summary, payload_json, source_run_id, created_at, expires_at
                    FROM review_memory WHERE repo_key=? AND kind=?
                    ORDER BY created_at DESC LIMIT ?
                    """,
                    (repo_key, kind, max(1, min(500, limit))),
                ).fetchall()
            else:
                rows = self._conn.execute(
                    """
                    SELECT memory_id, repo_key, kind, fingerprint, file_path, category,
                           title, summary, payload_json, source_run_id, created_at, expires_at
                    FROM review_memory WHERE repo_key=?
                    ORDER BY created_at DESC LIMIT ?
                    """,
                    (repo_key, max(1, min(500, limit))),
                ).fetchall()
            self._conn.commit()
        entries: list[ReviewMemoryEntry] = []
        for row in rows:
            try:
                payload = json.loads(row["payload_json"] or "{}")
            except ValueError:
                payload = {}
            entries.append(
                ReviewMemoryEntry(
                    memory_id=str(row["memory_id"]),
                    repo_key=str(row["repo_key"]),
                    kind=row["kind"],
                    fingerprint=str(row["fingerprint"] or ""),
                    file_path=row["file_path"],
                    category=row["category"],
                    title=str(row["title"] or ""),
                    summary=str(row["summary"] or ""),
                    payload=payload if isinstance(payload, dict) else {},
                    source_run_id=row["source_run_id"],
                    created_at=str(row["created_at"]),
                    expires_at=row["expires_at"],
                )
            )
        return entries

    def delete_memory(self, repo_key: str, memory_id: str) -> bool:
        """Delete one memory record only inside its owning repository namespace."""
        with self._lock:
            cur = self._conn.execute(
                "DELETE FROM review_memory WHERE repo_key=? AND memory_id=?", (repo_key, memory_id)
            )
            self._conn.commit()
            return cur.rowcount > 0

    def delete_repo_memory(self, repo_key: str) -> int:
        """Delete all memory for one repository."""
        with self._lock:
            cur = self._conn.execute("DELETE FROM review_memory WHERE repo_key=?", (repo_key,))
            self._conn.commit()
            return int(cur.rowcount or 0)

    def purge_expired_memory(self) -> int:
        """Remove expired memory records across repositories."""
        with self._lock:
            cur = self._conn.execute(
                "DELETE FROM review_memory WHERE expires_at IS NOT NULL AND expires_at <= ?",
                (utc_now_iso(),),
            )
            self._conn.commit()
            return int(cur.rowcount or 0)

    def get_cached_review(self, cache_key: str) -> ReviewResult | None:
        """Return a non-expired cached ReviewResult for an identical review input."""
        with self._lock:
            row = self._conn.execute(
                "SELECT result_json, expires_at FROM review_result_cache WHERE cache_key=?",
                (cache_key,),
            ).fetchone()
            if row is None:
                return None
            expires_at = row["expires_at"]
            if expires_at is not None and str(expires_at) <= utc_now_iso():
                self._conn.execute("DELETE FROM review_result_cache WHERE cache_key=?", (cache_key,))
                self._conn.commit()
                return None
            try:
                return ReviewResult.model_validate_json(str(row["result_json"]))
            except ValueError:
                return None

    def put_cached_review(
        self,
        cache_key: str,
        result: ReviewResult,
        *,
        ttl_days: int = 7,
        model_provider: str = "",
        model_name: str = "",
    ) -> None:
        """Persist a redacted final result for cache reuse until expiry."""
        expires = (datetime.now(UTC) + timedelta(days=max(1, ttl_days))).isoformat()
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO review_result_cache (
                    cache_key, result_json, model_provider, model_name, diff_sha256, created_at, expires_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(cache_key) DO UPDATE SET
                    result_json=excluded.result_json,
                    model_provider=excluded.model_provider,
                    model_name=excluded.model_name,
                    diff_sha256=excluded.diff_sha256,
                    created_at=excluded.created_at,
                    expires_at=excluded.expires_at
                """,
                (
                    cache_key,
                    result.model_dump_json(),
                    model_provider,
                    model_name,
                    result.diff_sha256,
                    utc_now_iso(),
                    expires,
                ),
            )
            self._conn.commit()

    def clear_review_cache(self) -> int:
        """Invalidate all cached review results."""
        with self._lock:
            cur = self._conn.execute("DELETE FROM review_result_cache")
            self._conn.commit()
            return int(cur.rowcount or 0)

    def purge_expired_cache(self) -> int:
        """Remove expired review result cache rows."""
        with self._lock:
            cur = self._conn.execute(
                "DELETE FROM review_result_cache WHERE expires_at IS NOT NULL AND expires_at <= ?",
                (utc_now_iso(),),
            )
            self._conn.commit()
            return int(cur.rowcount or 0)

    # ---- Auto-Fix persistence, cache, and audit trail (thread-safe) ----
    def save_fix_proposal(self, proposal: Any, *, cache_key: str = "") -> None:
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO fix_proposals (
                    fix_id, run_id, finding_id, status, risk_level, language, severity,
                    cache_key, proposal_json, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(fix_id) DO UPDATE SET
                    status=excluded.status,
                    risk_level=excluded.risk_level,
                    proposal_json=excluded.proposal_json,
                    updated_at=excluded.updated_at
                """,
                (
                    proposal.fix_id,
                    proposal.run_id,
                    proposal.finding_id,
                    proposal.status.value,
                    proposal.risk_level,
                    proposal.language,
                    proposal.severity,
                    cache_key,
                    proposal.model_dump_json(),
                    proposal.created_at,
                    proposal.updated_at,
                ),
            )
            self._conn.commit()

    def get_fix_proposal(self, fix_id: str) -> Any:
        from pr_sentinel.autofix.models import FixProposal

        with self._lock:
            row = self._conn.execute(
                "SELECT proposal_json FROM fix_proposals WHERE fix_id=?", (fix_id,)
            ).fetchone()
            if row is None:
                return None
            return FixProposal.model_validate_json(str(row["proposal_json"]))

    def list_fix_proposals(
        self,
        *,
        run_id: str | None = None,
        severity: str | None = None,
        language: str | None = None,
        status: str | None = None,
        risk_level: str | None = None,
        limit: int = 200,
    ) -> list[Any]:
        from pr_sentinel.autofix.models import FixProposal

        run_f = run_id or None
        sev_f = severity.lower() if severity else None
        lang_f = language.lower() if language else None
        status_f = status.upper() if status else None
        risk_f = risk_level.lower() if risk_level else None
        lim = max(1, min(1000, limit))
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT proposal_json FROM fix_proposals
                WHERE (? IS NULL OR run_id=?)
                  AND (? IS NULL OR severity=?)
                  AND (? IS NULL OR language=?)
                  AND (? IS NULL OR status=?)
                  AND (? IS NULL OR risk_level=?)
                ORDER BY updated_at DESC
                LIMIT ?
                """,
                (run_f, run_f, sev_f, sev_f, lang_f, lang_f, status_f, status_f, risk_f, risk_f, lim),
            ).fetchall()
            return [FixProposal.model_validate_json(str(r["proposal_json"])) for r in rows]

    def get_cached_fix(self, cache_key: str) -> tuple[dict[str, Any], int, int] | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT response_json, tokens_in, tokens_out FROM fix_cache WHERE cache_key=?",
                (cache_key,),
            ).fetchone()
            if row is None:
                return None
            return json.loads(str(row["response_json"])), int(row["tokens_in"]), int(row["tokens_out"])

    def put_cached_fix(
        self,
        cache_key: str,
        model_provider: str,
        model_name: str,
        response: dict[str, Any],
        tokens_in: int,
        tokens_out: int,
    ) -> None:
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO fix_cache (cache_key, model_provider, model_name, response_json, tokens_in, tokens_out, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(cache_key) DO UPDATE SET
                    response_json=excluded.response_json,
                    tokens_in=excluded.tokens_in,
                    tokens_out=excluded.tokens_out,
                    created_at=excluded.created_at
                """,
                (cache_key, model_provider, model_name, json.dumps(response), tokens_in, tokens_out, utc_now_iso()),
            )
            self._conn.commit()

    def record_fix_audit(self, entry: Any) -> None:
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO fix_audit_log (audit_id, fix_id, run_id, action, actor, status, patch_sha256, detail, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    entry.audit_id,
                    entry.fix_id,
                    entry.run_id,
                    entry.action,
                    entry.actor,
                    entry.status,
                    entry.patch_sha256,
                    entry.detail,
                    entry.created_at,
                ),
            )
            self._conn.commit()

    def list_fix_audit(self, fix_id: str) -> list[Any]:
        from pr_sentinel.autofix.models import FixAuditEntry

        with self._lock:
            rows = self._conn.execute(
                """
                SELECT audit_id, fix_id, run_id, action, actor, status, patch_sha256, detail, created_at
                FROM fix_audit_log WHERE fix_id=? ORDER BY created_at DESC
                """,
                (fix_id,),
            ).fetchall()
            return [FixAuditEntry(**dict(r)) for r in rows]

    # ---- Phase 5: Autonomous Repository Intelligence persistence (thread-safe) ----
    def get_repo_file_hashes(self, repo_id: str) -> dict[str, str]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT file_path, sha256 FROM repo_index_files WHERE repo_id=?", (repo_id,)
            ).fetchall()
            return {str(r["file_path"]): str(r["sha256"]) for r in rows}

    def upsert_repo_indexed_file(self, item: Any) -> None:
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO repo_index_files (
                    repo_id, file_path, sha256, language, size_bytes, is_test,
                    imports_json, endpoints_json, models_json, metrics_json, search_text, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(repo_id, file_path) DO UPDATE SET
                    sha256=excluded.sha256,
                    language=excluded.language,
                    size_bytes=excluded.size_bytes,
                    is_test=excluded.is_test,
                    imports_json=excluded.imports_json,
                    endpoints_json=excluded.endpoints_json,
                    models_json=excluded.models_json,
                    metrics_json=excluded.metrics_json,
                    search_text=excluded.search_text,
                    updated_at=excluded.updated_at
                """,
                (
                    item.repo_id,
                    item.file_path,
                    item.sha256,
                    item.language,
                    item.size_bytes,
                    1 if item.is_test else 0,
                    json.dumps(item.imports),
                    json.dumps([e.model_dump(mode="json") for e in item.endpoints]),
                    json.dumps([m.model_dump(mode="json") for m in item.models]),
                    json.dumps({"line_count": item.line_count, "max_complexity": item.max_complexity}),
                    item.search_text,
                    utc_now_iso(),
                ),
            )
            self._conn.execute(
                "DELETE FROM repo_index_symbols WHERE repo_id=? AND file_path=?",
                (item.repo_id, item.file_path),
            )
            self._conn.executemany(
                """
                INSERT INTO repo_index_symbols (
                    repo_id, file_path, name, kind, line_start, line_end, complexity, signature, docstring
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    (
                        item.repo_id,
                        item.file_path,
                        s.name,
                        s.kind,
                        s.line_start,
                        s.line_end,
                        s.complexity,
                        s.signature,
                        s.docstring,
                    )
                    for s in item.symbols
                ],
            )
            self._conn.commit()

    def delete_repo_indexed_files(self, repo_id: str, paths: list[str]) -> None:
        with self._lock:
            self._conn.executemany(
                "DELETE FROM repo_index_files WHERE repo_id=? AND file_path=?",
                [(repo_id, p) for p in paths],
            )
            self._conn.executemany(
                "DELETE FROM repo_index_symbols WHERE repo_id=? AND file_path=?",
                [(repo_id, p) for p in paths],
            )
            self._conn.commit()

    def load_repo_indexed_files(self, repo_id: str) -> list[Any]:
        from pr_sentinel.autonomous.models import IndexedFile, RepoEndpoint, RepoSchemaModel

        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM repo_index_files WHERE repo_id=? ORDER BY file_path", (repo_id,)
            ).fetchall()
            out = []
            for r in rows:
                metrics = json.loads(str(r["metrics_json"] or "{}"))
                out.append(
                    IndexedFile(
                        repo_id=str(r["repo_id"]),
                        file_path=str(r["file_path"]),
                        sha256=str(r["sha256"]),
                        language=str(r["language"]),
                        size_bytes=int(r["size_bytes"]),
                        is_test=bool(r["is_test"]),
                        line_count=int(metrics.get("line_count", 0)),
                        max_complexity=int(metrics.get("max_complexity", 1)),
                        imports=json.loads(str(r["imports_json"] or "[]")),
                        endpoints=[RepoEndpoint.model_validate(e) for e in json.loads(str(r["endpoints_json"] or "[]"))],
                        models=[RepoSchemaModel.model_validate(m) for m in json.loads(str(r["models_json"] or "[]"))],
                        search_text=str(r["search_text"] or ""),
                    )
                )
            return out

    def load_repo_symbols(self, repo_id: str, file_path: str) -> list[Any]:
        from pr_sentinel.autonomous.models import IndexedSymbol

        with self._lock:
            rows = self._conn.execute(
                """
                SELECT file_path, name, kind, line_start, line_end, complexity, signature, docstring
                FROM repo_index_symbols WHERE repo_id=? AND file_path=? ORDER BY line_start
                """,
                (repo_id, file_path),
            ).fetchall()
            return [IndexedSymbol(**dict(r)) for r in rows]

    def count_repo_symbols(self, repo_id: str) -> int:
        with self._lock:
            row = self._conn.execute(
                "SELECT COUNT(*) FROM repo_index_symbols WHERE repo_id=?", (repo_id,)
            ).fetchone()
            return int(row[0]) if row else 0

    def replace_repo_edges(self, repo_id: str, edges: list[Any]) -> None:
        with self._lock:
            self._conn.execute("DELETE FROM repo_index_edges WHERE repo_id=?", (repo_id,))
            self._conn.executemany(
                "INSERT INTO repo_index_edges (repo_id, source_file, target_file, kind, symbol) VALUES (?, ?, ?, ?, ?)",
                [(repo_id, e.source_file, e.target_file, e.kind, e.symbol) for e in edges],
            )
            self._conn.commit()

    def load_repo_edges(self, repo_id: str) -> list[Any]:
        from pr_sentinel.core.models import DependencyEdge

        with self._lock:
            rows = self._conn.execute(
                "SELECT source_file, target_file, kind, symbol FROM repo_index_edges WHERE repo_id=?",
                (repo_id,),
            ).fetchall()
            return [DependencyEdge(**dict(r)) for r in rows]

    def has_autonomous_event(self, event_id: str) -> bool:
        with self._lock:
            row = self._conn.execute(
                "SELECT 1 FROM autonomous_events WHERE event_id=?", (event_id,)
            ).fetchone()
            return row is not None

    def save_autonomous_event(self, event: Any, *, status: str = "QUEUED") -> None:
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO autonomous_events (
                    event_id, provider, repo_id, event_type, pr_number, before_sha, after_sha,
                    forced, status, payload_summary_json, received_at, processed_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(event_id) DO UPDATE SET status=excluded.status, processed_at=excluded.processed_at
                """,
                (
                    event.event_id,
                    event.provider,
                    event.repo_id,
                    event.event_type.value,
                    event.pr_number,
                    event.before_sha,
                    event.after_sha,
                    1 if event.forced else 0,
                    status,
                    json.dumps({"summary": event.summary, "workflow_name": event.workflow_name, "deps": event.changed_dependencies}),
                    event.received_at,
                    utc_now_iso() if status != "QUEUED" else None,
                ),
            )
            self._conn.commit()

    def list_autonomous_events(self, *, repo_id: str | None = None, limit: int = 100) -> list[dict[str, Any]]:
        rf = repo_id or None
        lim = max(1, min(500, limit))
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT event_id, provider, repo_id, event_type, pr_number, before_sha, after_sha,
                       forced, status, payload_summary_json, received_at, processed_at
                FROM autonomous_events
                WHERE (? IS NULL OR repo_id=?)
                ORDER BY received_at DESC LIMIT ?
                """,
                (rf, rf, lim),
            ).fetchall()
            return [dict(r) for r in rows]

    def count_recent_events(self, repo_id: str, event_type: str) -> int:
        with self._lock:
            row = self._conn.execute(
                "SELECT COUNT(*) FROM autonomous_events WHERE repo_id=? AND event_type=?",
                (repo_id, event_type),
            ).fetchone()
            return int(row[0]) if row else 0

    def save_agent_run(self, result: Any) -> None:
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO agent_runs (
                    workflow_id, event_id, repo_id, event_type, pr_number, base_sha, head_sha,
                    status, result_json, started_at, finished_at, duration_ms, tokens_in, tokens_out,
                    estimated_cost_usd, retry_count, failed_tasks
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(workflow_id) DO UPDATE SET
                    status=excluded.status,
                    result_json=excluded.result_json,
                    finished_at=excluded.finished_at,
                    duration_ms=excluded.duration_ms,
                    tokens_in=excluded.tokens_in,
                    tokens_out=excluded.tokens_out,
                    estimated_cost_usd=excluded.estimated_cost_usd,
                    retry_count=excluded.retry_count,
                    failed_tasks=excluded.failed_tasks
                """,
                (
                    result.workflow_id,
                    result.event_id,
                    result.repo_id,
                    result.event_type.value,
                    result.pr_number,
                    result.base_sha,
                    result.head_sha,
                    result.status,
                    result.model_dump_json(),
                    result.started_at,
                    result.finished_at or None,
                    result.duration_ms,
                    result.tokens_in,
                    result.tokens_out,
                    result.estimated_cost_usd,
                    result.retry_count,
                    result.failed_tasks,
                ),
            )
            self._conn.commit()

    def get_agent_run(self, workflow_id: str) -> Any:
        from pr_sentinel.autonomous.models import AutonomousWorkflowResult

        with self._lock:
            row = self._conn.execute(
                "SELECT result_json FROM agent_runs WHERE workflow_id=?", (workflow_id,)
            ).fetchone()
            if row is None:
                return None
            return AutonomousWorkflowResult.model_validate_json(str(row["result_json"]))

    def list_agent_runs(self, *, repo_id: str | None = None, limit: int = 100) -> list[Any]:
        from pr_sentinel.autonomous.models import AutonomousWorkflowResult

        rf = repo_id or None
        lim = max(1, min(500, limit))
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT result_json FROM agent_runs
                WHERE (? IS NULL OR repo_id=?)
                ORDER BY started_at DESC LIMIT ?
                """,
                (rf, rf, lim),
            ).fetchall()
            return [AutonomousWorkflowResult.model_validate_json(str(r["result_json"])) for r in rows]

    def save_agent_task(self, task: Any) -> None:
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO agent_tasks (
                    task_id, workflow_id, agent_role, priority, status, model_provider, model_name,
                    attempts, duration_ms, tokens_in, tokens_out, estimated_cost_usd,
                    error_detail, summary_json, started_at, finished_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(task_id) DO UPDATE SET
                    status=excluded.status,
                    attempts=excluded.attempts,
                    duration_ms=excluded.duration_ms,
                    tokens_in=excluded.tokens_in,
                    tokens_out=excluded.tokens_out,
                    estimated_cost_usd=excluded.estimated_cost_usd,
                    error_detail=excluded.error_detail,
                    summary_json=excluded.summary_json,
                    finished_at=excluded.finished_at
                """,
                (
                    task.task_id,
                    task.workflow_id,
                    task.agent_role.value,
                    task.priority,
                    task.status,
                    task.model_provider,
                    task.model_name,
                    task.attempts,
                    task.duration_ms,
                    task.tokens_in,
                    task.tokens_out,
                    task.estimated_cost_usd,
                    task.error_detail,
                    json.dumps(task.summary),
                    task.started_at,
                    task.finished_at,
                ),
            )
            self._conn.commit()

    def record_agent_event(self, entry: Any) -> None:
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO agent_events (log_id, workflow_id, agent_role, level, message, metadata_json, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    entry.log_id,
                    entry.workflow_id,
                    entry.agent_role.value,
                    entry.level,
                    entry.message,
                    json.dumps(entry.metadata),
                    entry.created_at,
                ),
            )
            self._conn.commit()

    def load_open_issue_history(self, repo_id: str) -> dict[str, dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM issue_history WHERE repo_id=? AND status='open'", (repo_id,)
            ).fetchall()
            return {str(r["fingerprint"]): dict(r) for r in rows}

    def update_issue_history(
        self,
        *,
        repo_id: str,
        workflow_id: str,
        current_sha: str,
        prioritized: list[Any],
        resolved_fingerprints: list[str],
    ) -> None:
        now = utc_now_iso()
        with self._lock:
            for pf in prioritized:
                self._conn.execute(
                    """
                    INSERT INTO issue_history (
                        repo_id, fingerprint, first_seen_sha, last_seen_sha, last_workflow_id,
                        status, severity, category, file_path, title, updated_at
                    ) VALUES (?, ?, ?, ?, ?, 'open', ?, ?, ?, ?, ?)
                    ON CONFLICT(repo_id, fingerprint) DO UPDATE SET
                        last_seen_sha=excluded.last_seen_sha,
                        last_workflow_id=excluded.last_workflow_id,
                        status='open',
                        severity=excluded.severity,
                        updated_at=excluded.updated_at
                    """,
                    (
                        repo_id,
                        pf.fingerprint,
                        current_sha,
                        current_sha,
                        workflow_id,
                        pf.finding.severity,
                        pf.finding.category,
                        pf.finding.file_path,
                        pf.finding.title[:160],
                        now,
                    ),
                )
            for fp in resolved_fingerprints:
                self._conn.execute(
                    "UPDATE issue_history SET status='resolved', updated_at=? WHERE repo_id=? AND fingerprint=?",
                    (now, repo_id, fp),
                )
            self._conn.commit()

    def save_recommendation(self, rec: Any) -> None:
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO autonomous_recommendations (
                    rec_id, workflow_id, repo_id, category, severity, priority_score, title, rec_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(rec_id) DO UPDATE SET priority_score=excluded.priority_score, rec_json=excluded.rec_json
                """,
                (
                    rec.rec_id,
                    rec.workflow_id,
                    rec.repo_id,
                    rec.category,
                    rec.severity,
                    rec.priority_score,
                    rec.title,
                    rec.model_dump_json(),
                    rec.created_at,
                ),
            )
            self._conn.commit()

    def list_recommendations(
        self,
        *,
        repo_id: str | None = None,
        severity: str | None = None,
        limit: int = 200,
    ) -> list[Any]:
        from pr_sentinel.autonomous.models import Recommendation

        rf = repo_id or None
        sf = severity.lower() if severity else None
        lim = max(1, min(1000, limit))
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT rec_json FROM autonomous_recommendations
                WHERE (? IS NULL OR repo_id=?) AND (? IS NULL OR severity=?)
                ORDER BY priority_score DESC, created_at DESC LIMIT ?
                """,
                (rf, rf, sf, sf, lim),
            ).fetchall()
            return [Recommendation.model_validate_json(str(r["rec_json"])) for r in rows]

    def has_comment_marker(self, marker_key: str) -> bool:
        with self._lock:
            row = self._conn.execute(
                "SELECT 1 FROM comment_markers WHERE marker_key=?", (marker_key,)
            ).fetchone()
            return row is not None

    def record_comment_marker(
        self, marker_key: str, repo_id: str, pr_number: int | None, head_sha: str, *, published: bool
    ) -> None:
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO comment_markers (marker_key, repo_id, pr_number, head_sha, published, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(marker_key) DO UPDATE SET published=excluded.published
                """,
                (marker_key, repo_id, pr_number, head_sha, 1 if published else 0, utc_now_iso()),
            )
            self._conn.commit()

    def get_autonomous_metrics(self, *, repo_id: str | None = None) -> Any:
        from pr_sentinel.autonomous.models import AutonomousMetrics

        runs = self.list_agent_runs(repo_id=repo_id, limit=500)
        events = self.list_autonomous_events(repo_id=repo_id, limit=500)
        recs = self.list_recommendations(repo_id=repo_id, limit=1000)
        with self._lock:
            fb_valid = int(
                self._conn.execute("SELECT COUNT(*) FROM finding_feedback WHERE verdict='valid'").fetchone()[0]
            )
            fb_fp = int(
                self._conn.execute("SELECT COUNT(*) FROM finding_feedback WHERE verdict='false_positive'").fetchone()[0]
            )
        total_fb = fb_valid + fb_fp
        durations = [r.duration_ms for r in runs if r.duration_ms > 0]
        tasks_ok = sum(sum(1 for t in r.tasks if t.status == "SUCCEEDED") for r in runs)
        tasks_fail = sum(sum(1 for t in r.tasks if t.status == "FAILED") for r in runs)
        return AutonomousMetrics(
            workflows_total=len(runs),
            workflows_completed=sum(1 for r in runs if r.status == "COMPLETED"),
            workflows_partial=sum(1 for r in runs if r.status == "PARTIAL"),
            workflows_failed=sum(1 for r in runs if r.status == "FAILED"),
            tasks_succeeded=tasks_ok,
            tasks_failed=tasks_fail,
            avg_duration_ms=round(sum(durations) / len(durations), 1) if durations else 0.0,
            total_tokens_in=sum(r.tokens_in for r in runs),
            total_tokens_out=sum(r.tokens_out for r in runs),
            total_estimated_cost_usd=round(sum(r.estimated_cost_usd for r in runs), 6),
            total_retries=sum(r.retry_count for r in runs),
            new_regressions=sum(len(r.regression.newly_introduced) for r in runs),
            open_recommendations=len(recs),
            webhook_events_processed=len(events),
            feedback_valid=fb_valid,
            feedback_false_positive=fb_fp,
            precision_estimate_pct=round((fb_valid / total_fb) * 100.0, 1) if total_fb else None,
        )
