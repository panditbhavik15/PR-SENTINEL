"""Proactive regression detection comparing commits, tracking tech debt, and checking fix regressions."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from pr_sentinel.autofix.models import FixStatus
from pr_sentinel.autofix.security import build_sandbox_env
from pr_sentinel.autonomous.models import PrioritizedFinding, RegressionReport
from pr_sentinel.core.redaction import redact_secrets
from pr_sentinel.storage.sqlite_store import SQLiteCheckpointStore


class RegressionDetector:
    """Distinguishes newly introduced risks from persisting technical debt and resolved findings."""

    def __init__(self, store: SQLiteCheckpointStore) -> None:
        self.store = store

    def evaluate(
        self,
        *,
        repo_id: str,
        workflow_id: str,
        current_sha: str,
        prioritized: list[PrioritizedFinding],
        workspace: Path | None = None,
        run_tests: bool = False,
        test_command: list[str] | None = None,
        timeout_s: float = 45.0,
        previous_sha: str = "",
    ) -> RegressionReport:
        prev_rows = self.store.load_open_issue_history(repo_id)
        prev_fps = set(prev_rows)
        curr_fps = {p.fingerprint for p in prioritized}

        newly: list[PrioritizedFinding] = []
        debt: list[PrioritizedFinding] = []
        for p in prioritized:
            if p.fingerprint in prev_fps:
                p.status = "persisting_debt"
                debt.append(p)
            else:
                p.status = "new"
                newly.append(p)

        resolved = sorted(prev_fps - curr_fps)

        # Check whether any candidate Auto-Fix proposals introduced validation regressions.
        fix_regs: list[dict[str, str]] = []
        for prop in self.store.list_fix_proposals(limit=200):
            if prop.status == FixStatus.VALIDATION_FAILED and prop.baseline_comparison and prop.baseline_comparison.new_failures:
                fix_regs.append(
                    {
                        "fix_id": prop.fix_id,
                        "finding_id": prop.finding_id,
                        "new_failures": ", ".join(prop.baseline_comparison.new_failures),
                    }
                )

        # Persist updated issue history.
        self.store.update_issue_history(
            repo_id=repo_id,
            workflow_id=workflow_id,
            current_sha=current_sha or "HEAD",
            prioritized=prioritized,
            resolved_fingerprints=resolved,
        )

        tests_executed = False
        tests_passed: bool | None = None
        test_summary = ""
        if run_tests and workspace is not None and workspace.is_dir():
            cmd = test_command or ([sys.executable, "-m", "pytest", "-q"] if (workspace / "tests").is_dir() else [])
            if cmd:
                tests_executed = True
                try:
                    proc = subprocess.run(
                        cmd,
                        cwd=str(workspace),
                        env=build_sandbox_env(),
                        capture_output=True,
                        text=True,
                        timeout=timeout_s,
                        shell=False,
                        check=False,
                    )
                    tests_passed = proc.returncode == 0
                    test_summary = redact_secrets(((proc.stdout or "") + "\n" + (proc.stderr or "")).strip())[:500]
                except (OSError, subprocess.TimeoutExpired) as exc:
                    tests_passed = False
                    test_summary = f"test execution error: {exc}"

        return RegressionReport(
            previous_sha=previous_sha,
            current_sha=current_sha,
            newly_introduced=newly,
            persisting_debt=debt,
            resolved_fingerprints=resolved,
            fix_regressions=fix_regs[:20],
            tests_executed=tests_executed,
            tests_passed=tests_passed,
            test_summary=test_summary,
        )
