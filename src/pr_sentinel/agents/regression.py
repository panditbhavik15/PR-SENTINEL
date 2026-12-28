"""Intelligent regression analysis using diff, AST symbols, test graph, and review memory."""

from __future__ import annotations

import hashlib
import re
from pathlib import Path

from pr_sentinel.agents.investigation import _find_related_tests
from pr_sentinel.agents.memory import MemoryContext
from pr_sentinel.core.models import (
    DiffHunk,
    FindingStatus,
    NormalizedDiff,
    ProvenanceLabel,
    RegressionAnalysis,
    RegressionIssue,
    ReviewFinding,
    VerificationState,
)
from pr_sentinel.core.redaction import redact_secrets
from pr_sentinel.intelligence.graph import DependencyGraph
from pr_sentinel.intelligence.parser import ParsedFileResult

_SECURITY_CHECK_RE = re.compile(
    r"(?i)\b(require_role|require_auth|require_permission|require_login|authenticate|authorize|"
    r"check_permission|is_authenticated|verify_token|verify_signature|csrf|rate_limit|sanitize[_a-z]*)\b"
)
_PY_SIG_RE = re.compile(r"^\s*(?:async\s+)?(?:def|class)\s+([A-Za-z_]\w*)\s*(\([^)]*\))?\s*:?")
_TS_SIG_RE = re.compile(
    r"^\s*(?:export\s+)?(?:default\s+)?(?:async\s+)?(?:function|class|interface)\s+([A-Za-z_$][\w$]*)\s*(\([^)]*\)|=\s*[({])?"
)
_TEST_ASSERT_RE = re.compile(r"(?i)(\bassert\b|assertEqual|assertTrue|assertFalse|expect\s*\()")
_TEST_WEAK_RE = re.compile(
    r"(?i)(pytest\.skip|@pytest\.mark\.skip|unittest\.skip|\.skip\s*\(|assert\s+True\b|expect\s*\(\s*true\s*\))"
)
_TEST_FILE_RE = re.compile(r"(?i)(^|/)(test_[^/]+\.py|[^/]+_test\.py|[^/]+\.(test|spec)\.[jt]sx?)$")


def _is_test_file(path: str) -> bool:
    return bool(_TEST_FILE_RE.search(path)) or "/tests/" in path.replace("\\", "/")


def _signature(text: str) -> tuple[str, str] | None:
    """Return (symbol name, normalized parameter text) for a definition line."""
    match = _PY_SIG_RE.match(text) or _TS_SIG_RE.match(text)
    if not match:
        return None
    return match.group(1), (match.group(2) or "").strip()


def _normalized(text: str) -> str:
    return " ".join(text.lower().split())


def _evidence_line(hunk: DiffHunk, *, prefer_added: bool = True) -> tuple[int, str] | None:
    ordered = hunk.lines if prefer_added else list(reversed(hunk.lines))
    for want in ("add", "context") if prefer_added else ("context", "add"):
        for ln in ordered:
            if ln.kind == want and ln.new_line is not None and ln.content.strip():
                return ln.new_line, ln.content.strip()
    return None


def _issue_id(kind: str, file_path: str, detail: str) -> str:
    return "reg-" + hashlib.sha256(f"{kind}:{file_path}:{detail}".encode()).hexdigest()[:12]


def _candidate_finding(
    *,
    issue: RegressionIssue,
    hunk: DiffHunk | None,
    evidence_line: tuple[int, str] | None,
    category: str,
    agent: str,
    related_tests: list[str],
) -> ReviewFinding | None:
    if evidence_line is None:
        return None
    line_no, snippet = evidence_line
    del hunk
    finding = ReviewFinding(
        finding_id="rf-" + hashlib.sha256(f"{issue.issue_id}:{line_no}".encode()).hexdigest()[:12],
        category=category,  # type: ignore[arg-type]
        title=issue.title[:160],
        description=issue.description[:4_000],
        file_path=issue.file_path,
        line_start=max(1, line_no),
        line_end=max(1, line_no),
        evidence_snippet=redact_secrets(snippet)[:500],
        why_it_matters=(
            "This change matches a regression-risk pattern and can break existing behavior or security."
        ),
        severity=issue.severity,
        confidence_label="medium",
        confidence_basis="deterministic_rule",
        suggested_remediation=issue.description[:500],
        root_cause=issue.description[:1_000],
        impact="Existing behavior, security controls, or dependent callers may be affected.",
        validation_method=(
            "Review the removed/changed lines in the diff and run related tests: "
            + (", ".join(related_tests) if related_tests else "add a focused regression test")
        )[:1_000],
        related_tests=related_tests,
        provenance=ProvenanceLabel.AI_SUGGESTED_FINDING,
        verification_state=VerificationState.MANUAL_CHECK_NEEDED,
        status=FindingStatus.NEEDS_VALIDATION,
        source_tools=["regression-analyzer"],
        agent=agent,
        agents=[agent],
        merged_count=1,
    )
    return finding


def analyze_regressions(
    normalized_diff: NormalizedDiff,
    *,
    parsed_files: dict[str, ParsedFileResult],
    graph: DependencyGraph,
    workspace: Path | None,
    memory: MemoryContext | None = None,
) -> tuple[RegressionAnalysis, list[ReviewFinding]]:
    """Return a bounded regression report and evidence-backed candidate findings."""
    issues: list[RegressionIssue] = []
    candidates: list[ReviewFinding] = []
    checks = {
        "reintroduced_bug": 0,
        "removed_security_check": 0,
        "api_contract_change": 0,
        "test_invalidation": 0,
    }
    tests_by_file: dict[str, list[str]] = {}
    for fdiff in normalized_diff.files:
        tests_by_file[fdiff.file_path] = _find_related_tests(fdiff.file_path, graph, workspace)

    accepted_fixes = memory.accepted_fixes if memory is not None else []
    for fdiff in normalized_diff.files:
        file_tests = tests_by_file.get(fdiff.file_path, [])
        current_symbols = {s.name for s in parsed_files[fdiff.file_path].symbols} if fdiff.file_path in parsed_files else set()

        # 1. Reintroduced previously fixed bugs.
        if accepted_fixes:
            added: list[tuple[int, str]] = []
            for hunk in fdiff.hunks:
                for ln in hunk.lines:
                    if ln.kind == "add" and ln.new_line is not None and ln.content.strip():
                        added.append((ln.new_line, ln.content.strip()))
            for fixed in accepted_fixes:
                if fixed.get("file_path") != fdiff.file_path:
                    continue
                checks["reintroduced_bug"] += 1
                old_snippet = _normalized(str(fixed.get("evidence_snippet", "")))
                if not old_snippet:
                    continue
                for line_no, content in added:
                    if old_snippet in _normalized(content) or _normalized(content) in old_snippet:
                        issue = RegressionIssue(
                            issue_id=_issue_id("reintroduced_bug", fdiff.file_path, f"{fixed.get('title')}:{line_no}"),
                            kind="reintroduced_bug",
                            severity="high",
                            file_path=fdiff.file_path,
                            line_start=line_no,
                            line_end=line_no,
                            title=f"Reintroduced previously fixed issue: {fixed.get('title', '')}"[:160],
                            description=(
                                "An added line matches code from a human-approved fix stored in repository memory. "
                                "Confirm the old defect was not reintroduced."
                            ),
                            evidence_snippet=content[:500],
                            related_tests=file_tests,
                            fingerprint=str(fixed.get("fingerprint", "")),
                            confidence_score=0.7,
                        )
                        issues.append(issue)
                        candidate = _candidate_finding(
                            issue=issue,
                            hunk=None,
                            evidence_line=(line_no, content),
                            category="regression",
                            agent="architecture",
                            related_tests=file_tests,
                        )
                        if candidate is not None:
                            candidates.append(candidate)
                        break

        # 2. Removed or weakened security checks.
        for hunk in fdiff.hunks:
            removed_checks = [
                ln.content.strip()
                for ln in hunk.lines
                if ln.kind == "delete" and ln.content.strip() and _SECURITY_CHECK_RE.search(ln.content)
            ]
            if not removed_checks:
                continue
            checks["removed_security_check"] += 1
            added_checks = [
                ln.content for ln in hunk.lines if ln.kind == "add" and _SECURITY_CHECK_RE.search(ln.content)
            ]
            if added_checks:
                continue
            ev = _evidence_line(hunk)
            first_removed = removed_checks[0]
            issue = RegressionIssue(
                issue_id=_issue_id("removed_security_check", fdiff.file_path, first_removed),
                kind="removed_security_check",
                severity="high",
                file_path=fdiff.file_path,
                line_start=ev[0] if ev else max(1, hunk.new_start),
                line_end=ev[0] if ev else max(1, hunk.new_start),
                title="Security or authorization check removed",
                description=(
                    "The diff removes a security check (for example authentication, authorization, CSRF, "
                    "rate limiting, or input sanitization) without adding a replacement in the same hunk. "
                    "Removed line: " + first_removed[:200]
                ),
                evidence_snippet=first_removed[:500],
                related_tests=file_tests,
                confidence_score=0.65,
            )
            issues.append(issue)
            candidate = _candidate_finding(
                issue=issue,
                hunk=hunk,
                evidence_line=ev,
                category="security",
                agent="security",
                related_tests=file_tests,
            )
            if candidate is not None:
                candidates.append(candidate)

        # 3. Breaking API / signature changes.
        removed_sigs: dict[str, tuple[str, int]] = {}
        added_sigs: dict[str, tuple[str, int]] = {}
        for hunk in fdiff.hunks:
            for ln in hunk.lines:
                sig = _signature(ln.content)
                if sig is None:
                    continue
                name, params = sig
                if ln.kind == "delete":
                    removed_sigs[name] = (params, ln.old_line or max(1, hunk.old_start))
                elif ln.kind == "add" and ln.new_line is not None:
                    added_sigs[name] = (params, ln.new_line)
        for name, (old_params, _old_line) in removed_sigs.items():
            new_entry = added_sigs.get(name)
            changed = new_entry is not None and new_entry[0] != old_params
            removed_without_replacement = (
                new_entry is None
                and fdiff.change_type != "deleted"
                and bool(current_symbols)
                and name not in current_symbols
            )
            if not changed and not removed_without_replacement:
                continue
            checks["api_contract_change"] += 1
            if new_entry is not None:
                line_no, params = new_entry[1], new_entry[0]
                added_line = next(
                    (
                        ln.content.strip()
                        for h in fdiff.hunks
                        for ln in h.lines
                        if ln.kind == "add" and ln.new_line == line_no
                    ),
                    f"{name}({params})",
                )
                contract_ev: tuple[int, str] | None = (line_no, added_line)
                desc = f"Signature of {name!r} changed from {old_params or '()'} to {params or '()'}."
            else:
                contract_ev = None
                for hunk in fdiff.hunks:
                    if any(
                        ln.kind == "delete" and (_signature(ln.content) or ("", ""))[0] == name
                        for ln in hunk.lines
                    ):
                        contract_ev = _evidence_line(hunk)
                        if contract_ev is not None:
                            break
                desc = f"Public symbol {name!r} was removed without an updated definition in this file."
            ev = contract_ev
            issue = RegressionIssue(
                issue_id=_issue_id("api_contract_change", fdiff.file_path, f"{name}:{old_params}"),
                kind="api_contract_change",
                severity="high" if changed else "medium",
                file_path=fdiff.file_path,
                line_start=ev[0] if ev else 1,
                line_end=ev[0] if ev else 1,
                title=f"Breaking API contract change for {name}",
                description=desc + " Check callers and update tests for the new contract.",
                evidence_snippet=(ev[1] if ev else f"{name}({old_params})")[:500],
                related_tests=file_tests,
                confidence_score=0.7,
            )
            issues.append(issue)
            candidate = _candidate_finding(
                issue=issue,
                hunk=None,
                evidence_line=ev,
                category="architecture",
                agent="architecture",
                related_tests=file_tests,
            )
            if candidate is not None:
                candidates.append(candidate)

        # 4. Weak assertions, skipped tests, or deleted tests.
        if _is_test_file(fdiff.file_path):
            checks["test_invalidation"] += 1
            for hunk in fdiff.hunks:
                weak_added = [
                    ln for ln in hunk.lines if ln.kind == "add" and ln.new_line is not None and _TEST_WEAK_RE.search(ln.content)
                ]
                removed_asserts = [ln for ln in hunk.lines if ln.kind == "delete" and _TEST_ASSERT_RE.search(ln.content)]
                removed_defs = [
                    ln
                    for ln in hunk.lines
                    if ln.kind == "delete" and re.match(r"^\s*(?:async\s+)?def\s+test_|^\s*(?:it|test)\s*\(", ln.content)
                ]
                for weak in weak_added[:3]:
                    ev = (weak.new_line or 1, weak.content.strip())
                    issue = RegressionIssue(
                        issue_id=_issue_id("test_invalidation", fdiff.file_path, f"weak:{ev[0]}"),
                        kind="test_invalidation",
                        severity="medium",
                        file_path=fdiff.file_path,
                        line_start=ev[0],
                        line_end=ev[0],
                        title="Test weakening or skip introduced",
                        description="A test adds a skip or trivial assertion, which can hide regressions.",
                        evidence_snippet=ev[1][:500],
                        related_tests=[fdiff.file_path],
                        confidence_score=0.7,
                    )
                    issues.append(issue)
                    candidate = _candidate_finding(
                        issue=issue,
                        hunk=hunk,
                        evidence_line=ev,
                        category="test_quality",
                        agent="test_quality",
                        related_tests=[fdiff.file_path],
                    )
                    if candidate is not None:
                        candidates.append(candidate)
                if removed_asserts or removed_defs:
                    detail_line = (removed_defs or removed_asserts)[0]
                    ev = _evidence_line(hunk)
                    issue = RegressionIssue(
                        issue_id=_issue_id("test_invalidation", fdiff.file_path, f"removed:{detail_line.old_line}"),
                        kind="test_invalidation",
                        severity="medium",
                        file_path=fdiff.file_path,
                        line_start=ev[0] if ev else max(1, detail_line.old_line or 1),
                        line_end=ev[0] if ev else max(1, detail_line.old_line or 1),
                        title="Test assertions or test cases removed",
                        description=(
                            "The diff removes test assertions or test functions; this can invalidate previously "
                            f"passing coverage. Removed: {detail_line.content.strip()[:200]}"
                        ),
                        evidence_snippet=detail_line.content.strip()[:500],
                        related_tests=[fdiff.file_path],
                        confidence_score=0.6,
                    )
                    issues.append(issue)
                    candidate = _candidate_finding(
                        issue=issue,
                        hunk=hunk,
                        evidence_line=ev,
                        category="test_quality",
                        agent="test_quality",
                        related_tests=[fdiff.file_path],
                    )
                    if candidate is not None:
                        candidates.append(candidate)

    issue_ids = {i.issue_id for i in issues}
    _ = issue_ids
    high_count = sum(1 for i in issues if i.severity in ("critical", "high"))
    med_count = sum(1 for i in issues if i.severity == "medium")
    low_count = sum(1 for i in issues if i.severity in ("low", "info"))
    risk_level = "high" if high_count else "medium" if med_count else "low" if low_count else "none"
    all_tests = sorted({t for tests in tests_by_file.values() for t in tests})
    summary = (
        f"Detected {len(issues)} regression risk(s): reintroduced={checks['reintroduced_bug']}, "
        f"removed_security_checks={checks['removed_security_check']}, "
        f"api_contract_changes={checks['api_contract_change']}, test_issues={checks['test_invalidation']}."
    )
    return (
        RegressionAnalysis(
            summary=summary,
            risk_level=risk_level,  # type: ignore[arg-type]
            issues=issues,
            checks_run=checks,
            related_tests=all_tests,
        ),
        candidates,
    )
