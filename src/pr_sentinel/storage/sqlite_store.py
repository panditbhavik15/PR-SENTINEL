"""SQLite WAL checkpoint store supporting resumable runs, ledger inspection, and purge."""

from __future__ import annotations

import json
import sqlite3
import threading
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from pr_sentinel.core.models import (
    BatchExecutionRecord,
    FileStatusEntry,
    RejectedFinding,
    ReviewFinding,
    ReviewResult,
    ScannerExecutionRecord,
    utc_now_iso,
)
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
                    SET status=?, partial=?, result_json=?, finished_at=?
                    WHERE run_id=?
                    """,
                    (
                        result.status,
                        1 if result.partial else 0,
                        result.model_dump_json(),
                        result.finished_at or utc_now_iso(),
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
                       model_provider, model_name, started_at, finished_at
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
