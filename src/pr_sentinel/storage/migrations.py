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
    (
        2,
        """
        -- Idempotency keys identify equivalent review inputs, not unique row IDs.
        -- Re-running the same diff under a new run_id must be allowed to be stored.
        CREATE TABLE review_runs_v2 (
            run_id TEXT PRIMARY KEY,
            idempotency_key TEXT NOT NULL,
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

        INSERT INTO review_runs_v2 (
            run_id, idempotency_key, provider, repo_ref, pr_number, base_sha, head_sha,
            diff_sha256, status, partial, model_provider, model_name, result_json,
            started_at, finished_at, expires_at
        )
        SELECT
            run_id, idempotency_key, provider, repo_ref, pr_number, base_sha, head_sha,
            diff_sha256, status, partial, model_provider, model_name, result_json,
            started_at, finished_at, expires_at
        FROM review_runs;

        DROP TABLE review_runs;
        ALTER TABLE review_runs_v2 RENAME TO review_runs;
        CREATE INDEX IF NOT EXISTS idx_review_runs_idempotency_key
            ON review_runs(idempotency_key);
        """,
    ),
    (
        3,
        """
        ALTER TABLE review_runs ADD COLUMN risk_score REAL NOT NULL DEFAULT 0;

        CREATE TABLE IF NOT EXISTS review_memory (
            memory_id TEXT PRIMARY KEY,
            repo_key TEXT NOT NULL,
            kind TEXT NOT NULL,
            fingerprint TEXT NOT NULL DEFAULT '',
            file_path TEXT,
            category TEXT,
            title TEXT NOT NULL DEFAULT '',
            summary TEXT NOT NULL DEFAULT '',
            payload_json TEXT NOT NULL DEFAULT '{}',
            source_run_id TEXT,
            created_at TEXT NOT NULL,
            expires_at TEXT
        );
        CREATE INDEX IF NOT EXISTS idx_review_memory_repo_kind
            ON review_memory(repo_key, kind, created_at);
        CREATE INDEX IF NOT EXISTS idx_review_memory_expires
            ON review_memory(expires_at);
        """,
    ),
    (
        4,
        """
        CREATE TABLE IF NOT EXISTS review_result_cache (
            cache_key TEXT PRIMARY KEY,
            result_json TEXT NOT NULL,
            model_provider TEXT NOT NULL DEFAULT '',
            model_name TEXT NOT NULL DEFAULT '',
            diff_sha256 TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL,
            expires_at TEXT
        );
        CREATE INDEX IF NOT EXISTS idx_review_result_cache_expires
            ON review_result_cache(expires_at);
        """,
    ),
    (
        5,
        """
        CREATE TABLE IF NOT EXISTS fix_proposals (
            fix_id TEXT PRIMARY KEY,
            run_id TEXT NOT NULL,
            finding_id TEXT NOT NULL,
            status TEXT NOT NULL,
            risk_level TEXT NOT NULL,
            language TEXT NOT NULL,
            severity TEXT NOT NULL,
            cache_key TEXT NOT NULL DEFAULT '',
            proposal_json TEXT NOT NULL,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );

        CREATE INDEX IF NOT EXISTS idx_fix_proposals_run ON fix_proposals(run_id);
        CREATE INDEX IF NOT EXISTS idx_fix_proposals_status ON fix_proposals(status);

        CREATE TABLE IF NOT EXISTS fix_audit_log (
            audit_id TEXT PRIMARY KEY,
            fix_id TEXT NOT NULL,
            run_id TEXT NOT NULL,
            action TEXT NOT NULL,
            actor TEXT NOT NULL,
            status TEXT NOT NULL,
            patch_sha256 TEXT NOT NULL DEFAULT '',
            detail TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL
        );

        CREATE INDEX IF NOT EXISTS idx_fix_audit_fix ON fix_audit_log(fix_id);

        CREATE TABLE IF NOT EXISTS fix_cache (
            cache_key TEXT PRIMARY KEY,
            model_provider TEXT NOT NULL,
            model_name TEXT NOT NULL,
            response_json TEXT NOT NULL,
            tokens_in INTEGER NOT NULL DEFAULT 0,
            tokens_out INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL
        );
        """,
    ),
    (
        6,
        """
        CREATE TABLE IF NOT EXISTS repo_index_files (
            repo_id TEXT NOT NULL,
            file_path TEXT NOT NULL,
            sha256 TEXT NOT NULL,
            language TEXT NOT NULL,
            size_bytes INTEGER NOT NULL DEFAULT 0,
            is_test INTEGER NOT NULL DEFAULT 0,
            imports_json TEXT NOT NULL DEFAULT '[]',
            endpoints_json TEXT NOT NULL DEFAULT '[]',
            models_json TEXT NOT NULL DEFAULT '[]',
            metrics_json TEXT NOT NULL DEFAULT '{}',
            search_text TEXT NOT NULL DEFAULT '',
            updated_at TEXT NOT NULL,
            PRIMARY KEY (repo_id, file_path)
        );

        CREATE INDEX IF NOT EXISTS idx_repo_index_files_repo ON repo_index_files(repo_id);

        CREATE TABLE IF NOT EXISTS repo_index_symbols (
            repo_id TEXT NOT NULL,
            file_path TEXT NOT NULL,
            name TEXT NOT NULL,
            kind TEXT NOT NULL,
            line_start INTEGER NOT NULL,
            line_end INTEGER NOT NULL,
            complexity INTEGER NOT NULL DEFAULT 1,
            signature TEXT NOT NULL DEFAULT '',
            docstring TEXT NOT NULL DEFAULT ''
        );

        CREATE INDEX IF NOT EXISTS idx_repo_index_symbols_repo_file ON repo_index_symbols(repo_id, file_path);

        CREATE TABLE IF NOT EXISTS repo_index_edges (
            repo_id TEXT NOT NULL,
            source_file TEXT NOT NULL,
            target_file TEXT NOT NULL,
            kind TEXT NOT NULL,
            symbol TEXT NOT NULL DEFAULT ''
        );

        CREATE INDEX IF NOT EXISTS idx_repo_index_edges_repo ON repo_index_edges(repo_id);

        CREATE TABLE IF NOT EXISTS autonomous_events (
            event_id TEXT PRIMARY KEY,
            provider TEXT NOT NULL,
            repo_id TEXT NOT NULL,
            event_type TEXT NOT NULL,
            pr_number INTEGER,
            before_sha TEXT NOT NULL DEFAULT '',
            after_sha TEXT NOT NULL DEFAULT '',
            forced INTEGER NOT NULL DEFAULT 0,
            status TEXT NOT NULL,
            payload_summary_json TEXT NOT NULL DEFAULT '{}',
            received_at TEXT NOT NULL,
            processed_at TEXT
        );

        CREATE INDEX IF NOT EXISTS idx_auto_events_repo ON autonomous_events(repo_id);

        CREATE TABLE IF NOT EXISTS agent_runs (
            workflow_id TEXT PRIMARY KEY,
            event_id TEXT NOT NULL DEFAULT '',
            repo_id TEXT NOT NULL,
            event_type TEXT NOT NULL,
            pr_number INTEGER,
            base_sha TEXT NOT NULL DEFAULT '',
            head_sha TEXT NOT NULL DEFAULT '',
            status TEXT NOT NULL,
            result_json TEXT NOT NULL,
            started_at TEXT NOT NULL,
            finished_at TEXT,
            duration_ms INTEGER NOT NULL DEFAULT 0,
            tokens_in INTEGER NOT NULL DEFAULT 0,
            tokens_out INTEGER NOT NULL DEFAULT 0,
            estimated_cost_usd REAL NOT NULL DEFAULT 0.0,
            retry_count INTEGER NOT NULL DEFAULT 0,
            failed_tasks INTEGER NOT NULL DEFAULT 0
        );

        CREATE INDEX IF NOT EXISTS idx_agent_runs_repo ON agent_runs(repo_id);

        CREATE TABLE IF NOT EXISTS agent_tasks (
            task_id TEXT PRIMARY KEY,
            workflow_id TEXT NOT NULL,
            agent_role TEXT NOT NULL,
            priority INTEGER NOT NULL DEFAULT 5,
            status TEXT NOT NULL,
            model_provider TEXT NOT NULL DEFAULT '',
            model_name TEXT NOT NULL DEFAULT '',
            attempts INTEGER NOT NULL DEFAULT 0,
            duration_ms INTEGER NOT NULL DEFAULT 0,
            tokens_in INTEGER NOT NULL DEFAULT 0,
            tokens_out INTEGER NOT NULL DEFAULT 0,
            estimated_cost_usd REAL NOT NULL DEFAULT 0.0,
            error_detail TEXT NOT NULL DEFAULT '',
            summary_json TEXT NOT NULL DEFAULT '{}',
            started_at TEXT,
            finished_at TEXT,
            FOREIGN KEY (workflow_id) REFERENCES agent_runs(workflow_id) ON DELETE CASCADE
        );

        CREATE INDEX IF NOT EXISTS idx_agent_tasks_wf ON agent_tasks(workflow_id);

        CREATE TABLE IF NOT EXISTS agent_events (
            log_id TEXT PRIMARY KEY,
            workflow_id TEXT NOT NULL,
            agent_role TEXT NOT NULL,
            level TEXT NOT NULL,
            message TEXT NOT NULL,
            metadata_json TEXT NOT NULL DEFAULT '{}',
            created_at TEXT NOT NULL,
            FOREIGN KEY (workflow_id) REFERENCES agent_runs(workflow_id) ON DELETE CASCADE
        );

        CREATE INDEX IF NOT EXISTS idx_agent_events_wf ON agent_events(workflow_id);

        CREATE TABLE IF NOT EXISTS issue_history (
            repo_id TEXT NOT NULL,
            fingerprint TEXT NOT NULL,
            first_seen_sha TEXT NOT NULL,
            last_seen_sha TEXT NOT NULL,
            last_workflow_id TEXT NOT NULL,
            status TEXT NOT NULL,
            severity TEXT NOT NULL,
            category TEXT NOT NULL,
            file_path TEXT NOT NULL,
            title TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            PRIMARY KEY (repo_id, fingerprint)
        );

        CREATE TABLE IF NOT EXISTS autonomous_recommendations (
            rec_id TEXT PRIMARY KEY,
            workflow_id TEXT NOT NULL,
            repo_id TEXT NOT NULL,
            category TEXT NOT NULL,
            severity TEXT NOT NULL,
            priority_score REAL NOT NULL DEFAULT 0.0,
            title TEXT NOT NULL,
            rec_json TEXT NOT NULL,
            created_at TEXT NOT NULL,
            FOREIGN KEY (workflow_id) REFERENCES agent_runs(workflow_id) ON DELETE CASCADE
        );

        CREATE INDEX IF NOT EXISTS idx_auto_recs_repo ON autonomous_recommendations(repo_id);

        CREATE TABLE IF NOT EXISTS comment_markers (
            marker_key TEXT PRIMARY KEY,
            repo_id TEXT NOT NULL,
            pr_number INTEGER,
            head_sha TEXT NOT NULL,
            published INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL
        );
        """,
    ),
)


def apply_migrations(conn: sqlite3.Connection) -> int:
    """Apply pending schema migrations idempotently and return the current schema version."""
    # Foreign keys must be off while migration 2 rebuilds the parent table.
    conn.execute("PRAGMA foreign_keys = OFF;")
    try:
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
    finally:
        conn.execute("PRAGMA foreign_keys = ON;")
    return current
