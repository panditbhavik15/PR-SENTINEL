"""Actionable evidence-backed autonomous recommendation generator."""

from __future__ import annotations

import hashlib

from pr_sentinel.autonomous.models import (
    AgentRole,
    ChangeImpactReport,
    PrioritizedFinding,
    Recommendation,
    RepoEvent,
    RepoEventType,
)
from pr_sentinel.storage.sqlite_store import SQLiteCheckpointStore


def _rec_id(workflow_id: str, category: str, target: str) -> str:
    return "rec-" + hashlib.sha256(f"{workflow_id}:{category}:{target}".encode()).hexdigest()[:14]


class RecommendationEngine:
    """Produces prioritized, evidence-backed engineering recommendations from shared context."""

    def __init__(self, store: SQLiteCheckpointStore) -> None:
        self.store = store

    def generate(
        self,
        *,
        workflow_id: str,
        repo_id: str,
        event: RepoEvent,
        impact: ChangeImpactReport,
        prioritized: list[PrioritizedFinding],
        complexity_hotspots: list[dict[str, object]] | None = None,
        boundary_violations: list[str] | None = None,
    ) -> list[Recommendation]:
        recs: list[Recommendation] = []

        # 1. Missing test coverage
        for rel in impact.files_missing_tests[:10]:
            recs.append(
                Recommendation(
                    rec_id=_rec_id(workflow_id, "missing_tests", rel),
                    workflow_id=workflow_id,
                    repo_id=repo_id,
                    category="missing_tests",
                    severity="medium",
                    priority_score=62.0,
                    title=f"Add unit tests for {rel}",
                    rationale="Modified source file has no linked test module in the repository dependency graph.",
                    evidence=f"No test_pair edge or matching test file detected for {rel}.",
                    affected_files=[rel],
                    suggested_action=f"Create targeted unit tests covering changed functions/branches in {rel}.",
                    source_agent=AgentRole.TESTING,
                )
            )

        # 2. Complex functions / refactor
        for spot in (complexity_hotspots or [])[:8]:
            fp = str(spot.get("file_path", ""))
            sym = str(spot.get("name", ""))
            cc = int(str(spot.get("complexity", 0)))
            recs.append(
                Recommendation(
                    rec_id=_rec_id(workflow_id, "refactor_complexity", f"{fp}:{sym}"),
                    workflow_id=workflow_id,
                    repo_id=repo_id,
                    category="refactor_complexity",
                    severity="medium" if cc < 18 else "high",
                    priority_score=min(85.0, 45.0 + cc * 1.5),
                    title=f"Refactor complex symbol `{sym}` (cyclomatic complexity {cc})",
                    rationale="High branching complexity increases regression risk and reduces testability.",
                    evidence=f"{fp}:{spot.get('line_start', 1)} measured complexity={cc}.",
                    affected_files=[fp] if fp else [],
                    suggested_action=f"Extract cohesive helpers and add branch unit tests for `{sym}`.",
                    source_agent=AgentRole.REVIEW,
                )
            )

        # 3. Vulnerable or changed dependencies
        if impact.changed_dependencies:
            recs.append(
                Recommendation(
                    rec_id=_rec_id(workflow_id, "vulnerable_dependency", ",".join(impact.changed_dependencies)),
                    workflow_id=workflow_id,
                    repo_id=repo_id,
                    category="vulnerable_dependency",
                    severity="high",
                    priority_score=74.0,
                    title="Audit updated dependency manifests for CVEs and license changes",
                    rationale="Dependency manifest modifications can introduce transitive vulnerabilities or breaking upgrades.",
                    evidence="Modified manifests: " + ", ".join(impact.changed_dependencies),
                    affected_files=impact.changed_dependencies,
                    suggested_action="Run OSV-Scanner / pip-audit / npm audit and verify lockfile integrity.",
                    source_agent=AgentRole.SECURITY,
                )
            )

        # 4. Architecture cycles & coupling & boundary violations
        for cyc in impact.dependency_cycles[:4]:
            recs.append(
                Recommendation(
                    rec_id=_rec_id(workflow_id, "architecture", "->".join(cyc)),
                    workflow_id=workflow_id,
                    repo_id=repo_id,
                    category="architecture",
                    severity="medium",
                    priority_score=58.0,
                    title="Break circular module dependency",
                    rationale="Import cycles complicate testing, initialization order, and modular evolution.",
                    evidence="Cycle detected: " + " -> ".join(cyc),
                    affected_files=list(dict.fromkeys(cyc)),
                    suggested_action="Extract shared interfaces/models into a leaf module imported by both sides.",
                    source_agent=AgentRole.ARCHITECTURE,
                )
            )
        for viol in (boundary_violations or [])[:6]:
            recs.append(
                Recommendation(
                    rec_id=_rec_id(workflow_id, "architecture", viol),
                    workflow_id=workflow_id,
                    repo_id=repo_id,
                    category="architecture",
                    severity="high",
                    priority_score=78.0,
                    title="Fix architectural layer boundary violation",
                    rationale="Core domain logic should remain decoupled from adapters, servers, and LLM SDKs.",
                    evidence=viol,
                    affected_files=[viol.split(":", 1)[0]] if ":" in viol else [],
                    suggested_action="Invert the dependency through a Protocol/interface implemented in an adapter layer.",
                    source_agent=AgentRole.ARCHITECTURE,
                )
            )

        # 5. Error handling / performance / security findings promoted into recommendations
        for pf in prioritized[:15]:
            f = pf.finding
            if f.category == "error_handling":
                recs.append(
                    Recommendation(
                        rec_id=_rec_id(workflow_id, "error_handling", pf.fingerprint),
                        workflow_id=workflow_id,
                        repo_id=repo_id,
                        category="error_handling",
                        severity=f.severity,
                        priority_score=pf.priority_score,
                        title=f"Harden error handling: {f.title}",
                        rationale=f.why_it_matters,
                        evidence=f"{f.file_path}:{f.line_start} — {f.evidence_snippet[:120]}",
                        affected_files=[f.file_path],
                        suggested_action=f.suggested_remediation or "Catch specific exceptions and log context.",
                        source_agent=AgentRole.REVIEW,
                    )
                )
            elif f.category == "performance":
                recs.append(
                    Recommendation(
                        rec_id=_rec_id(workflow_id, "performance", pf.fingerprint),
                        workflow_id=workflow_id,
                        repo_id=repo_id,
                        category="performance",
                        severity=f.severity,
                        priority_score=pf.priority_score,
                        title=f"Optimize code path: {f.title}",
                        rationale=f.why_it_matters,
                        evidence=f"{f.file_path}:{f.line_start} — {f.evidence_snippet[:120]}",
                        affected_files=[f.file_path],
                        suggested_action=f.suggested_remediation or "Profile hot path and reduce redundant work.",
                        source_agent=AgentRole.REVIEW,
                    )
                )
            elif f.category in ("security", "secret") and pf.status == "new":
                recs.append(
                    Recommendation(
                        rec_id=_rec_id(workflow_id, "security", pf.fingerprint),
                        workflow_id=workflow_id,
                        repo_id=repo_id,
                        category="security",
                        severity=f.severity,
                        priority_score=pf.priority_score,
                        title=f"Remediate new security finding: {f.title}",
                        rationale=f.why_it_matters,
                        evidence=f"{f.file_path}:{f.line_start} — {f.evidence_snippet[:120]}",
                        affected_files=[f.file_path],
                        suggested_action=f.suggested_remediation or "Apply minimal safe fix and validate in sandbox.",
                        source_agent=AgentRole.SECURITY,
                    )
                )

        # 6. Recurring CI workflow failure recommendation
        if event.event_type == RepoEventType.WORKFLOW_FAILED:
            wf_name = event.workflow_name or "CI workflow"
            prev_failures = self.store.count_recent_events(repo_id, RepoEventType.WORKFLOW_FAILED.value)
            recs.append(
                Recommendation(
                    rec_id=_rec_id(workflow_id, "ci_failure", wf_name),
                    workflow_id=workflow_id,
                    repo_id=repo_id,
                    category="ci_failure",
                    severity="high" if prev_failures >= 2 else "medium",
                    priority_score=82.0 if prev_failures >= 2 else 66.0,
                    title=f"Resolve {'recurring ' if prev_failures >= 2 else ''}CI failure in {wf_name}",
                    rationale=f"Detected {prev_failures} workflow_failed event(s) for repository {repo_id}.",
                    evidence=event.summary or f"Workflow `{wf_name}` failed at SHA {event.after_sha[:12]}.",
                    affected_files=impact.changed_files[:5],
                    suggested_action="Inspect failing CI job logs, reproduce deterministically locally, and add a regression test.",
                    source_agent=AgentRole.COORDINATOR,
                )
            )

        recs.sort(key=lambda r: r.priority_score, reverse=True)
        return recs
