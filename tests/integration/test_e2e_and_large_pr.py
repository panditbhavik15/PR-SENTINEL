"""Integration & E2E tests: real local git repo, 8k-line completeness, crash-resume parity, CLI, and FastAPI."""

from __future__ import annotations

import subprocess
from pathlib import Path

from benchmarks.fixtures import generate_tiered_diff
from fastapi.testclient import TestClient

from pr_sentinel.cli.main import main as cli_main
from pr_sentinel.config import LimitsConfig, SentinelConfig
from pr_sentinel.core.engine import ReviewEngine
from pr_sentinel.providers.llm.mock import MockModelProvider
from pr_sentinel.server.app import create_app
from pr_sentinel.storage.sqlite_store import SQLiteCheckpointStore


def test_large_8000_line_pr_zero_silent_skips() -> None:
    diff, _truth = generate_tiered_diff(8_000)
    total_lines = sum(f.total_changed_lines for f in diff.files)
    assert total_lines >= 8_000

    res = ReviewEngine(
        model_provider=MockModelProvider(),
        limits=LimitsConfig(max_batches=500, batch_token_budget=6_000),
    ).review(diff)
    c = res.completeness
    assert c.accounted_pct == 100.0
    assert c.reviewed_files + c.excluded_files + c.failed_files + c.pending_files == len(diff.files)
    assert c.excluded_files >= 2  # package-lock.json + generated messages_pb2.py
    assert c.failed_files == 0 and c.pending_files == 0
    assert res.status == "COMPLETED"
    assert res.partial is False


def test_crash_and_resume_skips_completed_batches_and_handles_partial(tmp_path: Path) -> None:
    diff, _ = generate_tiered_diff(1_200)
    store = SQLiteCheckpointStore(tmp_path / "resume.db")
    try:
        # First pass trips circuit breaker after 1 failure -> honest PARTIAL report.
        flaky = MockModelProvider(fail_first_n=100)
        partial_res = ReviewEngine(
            model_provider=flaky,
            limits=LimitsConfig(max_retries=0, circuit_breaker_threshold=1, batch_token_budget=1_500),
            checkpoint_store=store,
            sleep_fn=lambda _a: None,
        ).review(diff, run_id="run-resume-test")
        assert partial_res.partial is True
        assert partial_res.status in ("PARTIAL", "FAILED")
        assert partial_res.completeness.failed_files >= 1 or partial_res.completeness.pending_files >= 1

        # Second pass with healthy provider completes remaining batches cleanly.
        healthy = MockModelProvider()
        resumed = ReviewEngine(
            model_provider=healthy,
            limits=LimitsConfig(max_retries=0, circuit_breaker_threshold=1, batch_token_budget=1_500),
            checkpoint_store=store,
        ).review(diff, run_id="run-resume-test", resume=True)
        assert resumed.partial is False
        assert resumed.status == "COMPLETED"
        calls_after_first = healthy.calls
        assert calls_after_first >= 1

        # Third pass resuming COMPLETED run should make ZERO LLM calls!
        third = MockModelProvider()
        again = ReviewEngine(
            model_provider=third,
            limits=LimitsConfig(max_retries=0, circuit_breaker_threshold=1, batch_token_budget=1_500),
            checkpoint_store=store,
        ).review(diff, run_id="run-resume-test", resume=True)
        assert third.calls == 0
        assert again.completeness.reviewed_files == resumed.completeness.reviewed_files
    finally:
        store.close()


def test_real_local_git_repo_cli_and_fastapi_e2e(tmp_path: Path, monkeypatch) -> None:
    repo = tmp_path / "sample_repo"
    repo.mkdir()
    subprocess.run(["git", "init", "-b", "main"], cwd=repo, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=repo, check=True)
    subprocess.run(["git", "config", "user.name", "Test User"], cwd=repo, check=True)
    (repo / "app.py").write_text("def hello():\n    return 'ok'\n", encoding="utf-8")
    subprocess.run(["git", "add", "."], cwd=repo, check=True)
    subprocess.run(["git", "commit", "-m", "initial"], cwd=repo, check=True, capture_output=True)

    subprocess.run(["git", "checkout", "-b", "feat"], cwd=repo, check=True, capture_output=True)
    (repo / "app.py").write_text(
        "def hello(val):\n    if val == None:\n        return 'none'\n    return val\n",
        encoding="utf-8",
    )
    (repo / "package-lock.json").write_text('{"lockfileVersion": 3}\n', encoding="utf-8")
    subprocess.run(["git", "add", "."], cwd=repo, check=True)
    subprocess.run(["git", "commit", "-m", "feat change"], cwd=repo, check=True, capture_output=True)

    db_file = tmp_path / "cli.db"
    out_md = tmp_path / "report.md"
    monkeypatch.setenv("PR_SENTINEL_DB_PATH", str(db_file))
    rc = cli_main(
        [
            "review",
            "--provider",
            "local",
            "--repo-path",
            str(repo),
            "--base",
            "main",
            "--head",
            "HEAD",
            "--model-provider",
            "mock",
            "--format",
            "markdown",
            "--out",
            str(out_md),
        ]
    )
    assert rc == 0
    md_text = out_md.read_text(encoding="utf-8")
    assert "File Processing Completeness Ledger" in md_text
    assert "EXCLUDED" in md_text

    # FastAPI server lifecycle against the same SQLite DB.
    cfg = SentinelConfig(db_path=db_file, model_provider="mock")
    store = SQLiteCheckpointStore(db_file)
    try:
        client = TestClient(create_app(cfg, store))
        assert client.get("/api/v1/health").status_code == 200
        assert client.get("/api/v1/ready").status_code == 200
        runs = client.get("/api/v1/runs").json()["runs"]
        assert len(runs) == 1
        rid = runs[0]["run_id"]
        assert client.get(f"/api/v1/runs/{rid}").status_code == 200
        assert client.get(f"/api/v1/runs/{rid}/files?status=EXCLUDED").json()["count"] == 1
        findings = client.get(f"/api/v1/runs/{rid}/findings").json()["findings"]
        assert len(findings) >= 1
        assert client.get(f"/api/v1/runs/{rid}/export?format=sarif").status_code == 200
        finding_id = findings[0]["finding_id"]
        fb = client.post(f"/api/v1/findings/{finding_id}/feedback?run_id={rid}", json={"verdict": "valid"})
        assert fb.status_code == 200
        missing_fb = client.post(f"/api/v1/findings/does-not-exist/feedback?run_id={rid}", json={"verdict": "valid"})
        assert missing_fb.status_code == 404
        assert client.delete(f"/api/v1/runs/{rid}").status_code == 200
        assert client.get(f"/api/v1/runs/{rid}").status_code == 404
    finally:
        store.close()
