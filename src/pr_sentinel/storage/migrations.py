"""Versioned SQLite schema migrations (WAL mode, portable SQL for future PostgreSQL migration)."""

from __future__ import annotations

import sqlite3

MIGRATIONS: tuple[tuple[int, str], ...] = (
    (
        1,
        """
        CREATE TABLE IF NOT EXISTS review_runs (
            run_id TEXT PRIMARY KEY,
            idempotency_key TEXT UNIQUE NOT NULL,
            provider TEXT NOT NULL,
            repo_ref TEXT NOT NULL,
            pr_number INTEGER,
            base_sha TEXT NOT NULL,
            head_sha TEXT NOT NULL,
            diff_sha256 TEXT NOT NULL,
            status TEXT NOT NULL,
            partial INTEGER NOT NULL DEFAULT 0,
            model_provider TEXT NOT NULL,
            model_name TEXT NOT NULL,
            result_json TEXT,
            started_at TEXT NOT NULL,
            finished_at TEXT,
            expires_at TEXT
        );

        CREATE TABLE IF NOT EXISTS file_statuses (
            run_id TEXT NOT NULL,
            file_path TEXT NOT NULL,
            status TEXT NOT NULL,
            classification TEXT NOT NULL,
            reason_code TEXT,
            reason_detail TEXT,
            entry_json TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            PRIMARY KEY (run_id, file_path),
            FOREIGN KEY (run_id) REFERENCES review_runs(run_id) ON DELETE CASCADE
        );

        CREATE TABLE IF NOT EXISTS review_batches (
            batch_id TEXT NOT NULL,
            run_id TEXT NOT NULL,
            group_id TEXT NOT NULL,
            batch_kind TEXT NOT NULL,
            input_hash TEXT NOT NULL,
            status TEXT NOT NULL,
            attempts INTEGER NOT NULL DEFAULT 0,
            tokens_in INTEGER NOT NULL DEFAULT 0,
            tokens_out INTEGER NOT NULL DEFAULT 0,
            latency_ms INTEGER,
            error_code TEXT,
            error_detail TEXT,
            findings_json TEXT,
            PRIMARY KEY (run_id, batch_id),
            FOREIGN KEY (run_id) REFERENCES review_runs(run_id) ON DELETE CASCADE
        );

        CREATE TABLE IF NOT EXISTS findings (
            finding_id TEXT NOT NULL,
            run_id TEXT NOT NULL,
            file_path TEXT NOT NULL,
            line_start INTEGER NOT NULL,
            severity TEXT NOT NULL,
            provenance TEXT NOT NULL,
            finding_json TEXT NOT NULL,
            PRIMARY KEY (run_id, finding_id),
            FOREIGN KEY (run_id) REFERENCES review_runs(run_id) ON DELETE CASCADE
        );

        CREATE TABLE IF NOT EXISTS rejected_findings (
            rejection_id TEXT NOT NULL,
            run_id TEXT NOT NULL,
            reason TEXT NOT NULL,
            rejection_json TEXT NOT NULL,
            PRIMARY KEY (run_id, rejection_id),
            FOREIGN KEY (run_id) REFERENCES review_runs(run_id) ON DELETE CASCADE
        );

        CREATE TABLE IF NOT EXISTS scanner_executions (
            run_id TEXT NOT NULL,
            tool_name TEXT NOT NULL,
            status TEXT NOT NULL,
            record_json TEXT NOT NULL,
            PRIMARY KEY (run_id, tool_name),
            FOREIGN KEY (run_id) REFERENCES review_runs(run_id) ON DELETE CASCADE
        );

        CREATE TABLE IF NOT EXISTS webhook_deliveries (
            delivery_id TEXT PRIMARY KEY,
            provider TEXT NOT NULL,
            received_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS finding_feedback (
            feedback_id INTEGER PRIMARY KEY AUTOINCREMENT,
            run_id TEXT NOT NULL,
            finding_id TEXT NOT NULL,
            verdict TEXT NOT NULL,
            note TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL
        );
        """,
    ),
)


def apply_migrations(conn: sqlite3.Connection) -> int:
    """Apply pending schema migrations idempotently and return the current schema version."""
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS schema_migrations (
            version INTEGER PRIMARY KEY,
            applied_at TEXT NOT NULL DEFAULT (datetime('now'))
        );
        """
    )
    row = conn.execute("SELECT COALESCE(MAX(version), 0) FROM schema_migrations").fetchone()
    current = int(row[0]) if row else 0
    for version, sql in MIGRATIONS:
        if version > current:
            conn.executescript(sql)
            conn.execute("INSERT INTO schema_migrations (version) VALUES (?)", (version,))
            current = version
    conn.commit()
    return current
