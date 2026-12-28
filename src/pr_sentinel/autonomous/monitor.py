"""Autonomous GitHub webhook monitor, scheduled scanner, and idempotent comment publisher."""

from __future__ import annotations

import hashlib
import logging
import threading
import uuid
from collections.abc import Callable
from typing import Any

from pr_sentinel.autonomous.indexer import extract_manifest_changes
from pr_sentinel.autonomous.models import AutonomousWorkflowResult, RepoEvent, RepoEventType
from pr_sentinel.core.redaction import redact_secrets, sanitize_outbound_markdown
from pr_sentinel.errors import SecurityPolicyError
from pr_sentinel.providers.git.github import verify_github_webhook_signature
from pr_sentinel.storage.sqlite_store import SQLiteCheckpointStore

logger = logging.getLogger("pr_sentinel.autonomous.monitor")


class RepositoryMonitor:
    """Normalizes GitHub webhook events with HMAC verification, force-push detection, and idempotency."""

    def __init__(self, store: SQLiteCheckpointStore, *, webhook_secret: str = "") -> None:
        self.store = store
        self.webhook_secret = webhook_secret

    def parse_github_event(
        self,
        *,
        event_name: str,
        delivery_id: str,
        payload: dict[str, Any],
        raw_body: bytes | None = None,
        signature_header: str = "",
        verify_signature: bool = True,
    ) -> tuple[RepoEvent | None, bool]:
        """Parse and record a GitHub webhook event idempotently.

        Returns ``(event, is_duplicate)``. Raises ``SecurityPolicyError`` on bad HMAC.
        """
        if verify_signature:
            body = raw_body if raw_body is not None else b""
            if not verify_github_webhook_signature(body, signature_header, self.webhook_secret):
                raise SecurityPolicyError("missing or invalid GitHub webhook HMAC signature")

        eid = delivery_id.strip() or ("evt-" + hashlib.sha256(str(sorted(payload.items())).encode()).hexdigest()[:16])
        if self.store.has_autonomous_event(eid):
            return None, True

        repo_obj = payload.get("repository") or {}
        repo_id = str(repo_obj.get("full_name") or repo_obj.get("name") or "unknown/repo")
        ev_low = event_name.strip().lower()
        event_type = RepoEventType.PUSH
        pr_number: int | None = None
        base_ref = "main"
        head_ref = "HEAD"
        before_sha = str(payload.get("before") or "")
        after_sha = str(payload.get("after") or "")
        forced = bool(payload.get("forced", False))
        workflow_name = ""
        changed_deps: list[str] = []
        should_analyze = True
        summary = ""

        if ev_low == "pull_request":
            pr = payload.get("pull_request") or {}
            action = str(payload.get("action") or "").lower()
            pr_number = int(pr.get("number") or payload.get("number") or 0) or None
            base_ref = str((pr.get("base") or {}).get("ref") or "main")
            head_ref = str((pr.get("head") or {}).get("ref") or "HEAD")
            before_sha = str(payload.get("before") or (pr.get("base") or {}).get("sha") or "")
            after_sha = str(payload.get("after") or (pr.get("head") or {}).get("sha") or "")
            if action == "opened":
                event_type = RepoEventType.PR_OPENED
            elif action == "reopened":
                event_type = RepoEventType.PR_REOPENED
            elif action == "closed":
                if pr.get("merged"):
                    event_type = RepoEventType.PR_MERGED
                    should_analyze = False
                else:
                    event_type = RepoEventType.PR_CLOSED
                    should_analyze = False
            elif action == "synchronize":
                event_type = RepoEventType.PR_FORCE_PUSH if forced else RepoEventType.PR_SYNCHRONIZE
            else:
                event_type = RepoEventType.PR_SYNCHRONIZE
                should_analyze = False
            summary = redact_secrets(f"PR #{pr_number} {action}: {str(pr.get('title') or '')[:140]}")

        elif ev_low == "push":
            ref = str(payload.get("ref") or "")
            head_ref = ref.removeprefix("refs/heads/") if ref else "HEAD"
            touched: list[str] = []
            for commit in payload.get("commits") or []:
                if isinstance(commit, dict):
                    for key in ("added", "modified", "removed"):
                        touched.extend(str(p) for p in (commit.get(key) or []))
            changed_deps = extract_manifest_changes(touched)
            if forced:
                event_type = RepoEventType.PR_FORCE_PUSH
            elif changed_deps:
                event_type = RepoEventType.DEPENDENCY_CHANGED
            else:
                event_type = RepoEventType.PUSH
            summary = redact_secrets(
                f"Push to {head_ref} ({len(touched)} file(s), forced={forced}, deps={len(changed_deps)})"
            )

        elif ev_low == "workflow_run":
            wf = payload.get("workflow_run") or {}
            conclusion = str(wf.get("conclusion") or "").lower()
            workflow_name = str(wf.get("name") or "CI")
            after_sha = str(wf.get("head_sha") or "")
            head_ref = str(wf.get("head_branch") or "HEAD")
            prs = wf.get("pull_requests") or []
            if prs and isinstance(prs[0], dict):
                pr_number = int(prs[0].get("number") or 0) or None
            event_type = RepoEventType.WORKFLOW_FAILED
            should_analyze = conclusion in ("failure", "timed_out", "action_required")
            summary = redact_secrets(f"Workflow `{workflow_name}` finished with conclusion={conclusion}")

        else:
            event_type = RepoEventType.MANUAL_SCAN
            should_analyze = False
            summary = f"Unsupported GitHub event `{ev_low}` logged for audit"

        event = RepoEvent(
            event_id=eid,
            provider="github",
            repo_id=repo_id,
            event_type=event_type,
            pr_number=pr_number,
            base_ref=base_ref,
            head_ref=head_ref,
            before_sha=before_sha,
            after_sha=after_sha,
            forced=forced,
            workflow_name=workflow_name,
            changed_dependencies=changed_deps,
            summary=summary,
            should_analyze=should_analyze,
            metadata={"github_event": ev_low, "action": payload.get("action")},
        )
        self.store.save_autonomous_event(event, status="QUEUED" if should_analyze else "IGNORED")
        return event, False

    def format_pr_comment(self, result: AutonomousWorkflowResult) -> str:
        """Render an idempotent, secret-redacted Markdown review summary (safe for GitHub PR comment)."""
        lines = [
            result.comment_marker,
            f"### PR Sentinel Autonomous Intelligence — `{result.status}`",
            f"- **Workflow:** `{result.workflow_id}` | **Event:** `{result.event_type.value}`",
            f"- **New risks:** {len(result.regression.newly_introduced)} | **Persisting debt:** {len(result.regression.persisting_debt)} | **Resolved:** {len(result.regression.resolved_fingerprints)}",
            f"- **Recommendations:** {len(result.recommendations)} | **Candidate fixes:** {len(result.candidate_fix_ids)} (require manual approval)",
            f"- **Tokens:** {result.tokens_in} in / {result.tokens_out} out | **Est. cost:** ${result.estimated_cost_usd:.4f}",
        ]
        if result.prioritized_findings:
            lines.append("\n#### Top Prioritized Findings")
            for pf in result.prioritized_findings[:5]:
                lines.append(
                    f"- **[{pf.priority_tier} · {pf.priority_score}]** `{pf.finding.file_path}:{pf.finding.line_start}` — {pf.finding.title} (`{pf.status}`)"
                )
        if result.recommendations:
            lines.append("\n#### Key Recommendations")
            for rec in result.recommendations[:5]:
                lines.append(f"- **[{rec.severity.upper()}]** {rec.title} — {rec.suggested_action}")
        lines.append("\n> *PR Sentinel never merges PRs, pushes commits, or alters protected branches automatically.*")
        return sanitize_outbound_markdown("\n".join(lines))

    def publish_comment_idempotent(
        self,
        result: AutonomousWorkflowResult,
        *,
        auto_publish: bool = False,
        poster: Callable[[str, int, str], None] | None = None,
    ) -> tuple[bool, str]:
        """Avoid duplicate PR comments using persisted marker keys; dry-run unless explicitly enabled."""
        marker_key = result.comment_marker
        if self.store.has_comment_marker(marker_key):
            return False, "duplicate_marker_skipped"
        body = self.format_pr_comment(result)
        if not auto_publish or poster is None or not result.pr_number:
            self.store.record_comment_marker(marker_key, result.repo_id, result.pr_number, result.head_sha, published=False)
            return False, "dry_run_recorded"
        poster(result.repo_id, result.pr_number, body)
        self.store.record_comment_marker(marker_key, result.repo_id, result.pr_number, result.head_sha, published=True)
        return True, "published"


class ScheduledMonitorLoop:
    """Opt-in background scheduler invoking a scan callback periodically until stopped."""

    def __init__(self, interval_s: float, callback: Callable[[RepoEvent], Any], *, repo_id: str) -> None:
        self.interval_s = max(0.05, interval_s)
        self.callback = callback
        self.repo_id = repo_id
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self.runs = 0

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, name="pr-sentinel-scheduler", daemon=True)
        self._thread.start()

    def stop(self, timeout_s: float = 2.0) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=timeout_s)

    def _loop(self) -> None:
        while not self._stop.is_set():
            ev = RepoEvent(
                event_id="sched-" + uuid.uuid4().hex[:12],
                provider="scheduler",
                repo_id=self.repo_id,
                event_type=RepoEventType.SCHEDULED_SCAN,
                summary=f"Scheduled repository intelligence scan for {self.repo_id}",
                should_analyze=True,
            )
            try:
                self.callback(ev)
                self.runs += 1
            except Exception as exc:  # pragma: no cover - defensive daemon guard
                logger.warning("scheduled scan failed: %s", exc)
            self._stop.wait(timeout=self.interval_s)
