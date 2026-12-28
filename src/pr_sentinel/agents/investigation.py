"""Autonomous bounded root-cause investigation for evidence-backed findings."""

from __future__ import annotations

import hashlib
import logging
import posixpath
from pathlib import Path

from pr_sentinel.core.batcher import estimate_tokens
from pr_sentinel.core.models import (
    FileDiff,
    InvestigationEvidence,
    ReviewFinding,
    RootCauseInvestigation,
    VerificationState,
)
from pr_sentinel.core.redaction import redact_secrets, sanitize_outbound_markdown
from pr_sentinel.intelligence.graph import DependencyGraph
from pr_sentinel.intelligence.parser import ParsedFileResult
from pr_sentinel.providers.git.local import load_safe_repo_file

logger = logging.getLogger("pr_sentinel.agents")


def _excerpt(text: str, max_chars: int = 1_200) -> str:
    text = redact_secrets(text)
    if len(text) <= max_chars:
        return text
    return text[:max_chars] + "\n...[truncated]"


def _existing_lines(f_diff: FileDiff | None, file_path: str, workspace: Path | None) -> list[str]:
    if f_diff is not None and f_diff.full_content is not None:
        return f_diff.full_content.splitlines()
    if workspace is not None:
        content = load_safe_repo_file(workspace, file_path)
        if content is not None:
            return content.splitlines()
    if f_diff is not None and f_diff.hunks:
        max_line = max((ln.new_line or 0) for h in f_diff.hunks for ln in h.lines)
        lines = [""] * max_line
        for hunk in f_diff.hunks:
            for ln in hunk.lines:
                if ln.new_line is not None and 1 <= ln.new_line <= max_line:
                    lines[ln.new_line - 1] = ln.content
        return lines
    return []


def _find_related_tests(
    file_path: str,
    graph: DependencyGraph,
    workspace: Path | None,
) -> list[str]:
    found: list[str] = []
    for neighbor in sorted(graph.neighbors(file_path)):
        if "test" in posixpath.basename(neighbor).lower() and neighbor not in found:
            found.append(neighbor)
    if workspace is not None and workspace.is_dir():
        stem = posixpath.splitext(posixpath.basename(file_path))[0]
        if stem:
            safe_stem = stem.replace("[", "").replace("]", "").replace("*", "")
            if safe_stem and "/" not in safe_stem and "\\" not in safe_stem:
                try:
                    candidates = sorted(workspace.glob(f"**/test_{safe_stem}*.py"))[:5]
                except OSError:
                    logger.debug("related test discovery failed", exc_info=True)
                    candidates = []
                for candidate in candidates:
                    try:
                        rel = candidate.resolve().relative_to(workspace.resolve()).as_posix()
                    except (OSError, ValueError):
                        continue
                    if rel not in found and load_safe_repo_file(workspace, rel) is not None:
                        found.append(rel)
    return found[:5]


class _InvestigationCollector:
    """Accumulates evidence excerpts within one finding's token budget."""

    def __init__(self, token_budget: int) -> None:
        self.token_budget = token_budget
        self.used_tokens = 0
        self.evidence: list[InvestigationEvidence] = []

    def add(self, item: InvestigationEvidence) -> bool:
        cost = max(1, estimate_tokens(item.excerpt))
        if self.used_tokens + cost > self.token_budget:
            return False
        self.used_tokens += cost
        self.evidence.append(item)
        return True


def investigate_findings(
    findings: list[ReviewFinding],
    *,
    diffs_by_path: dict[str, FileDiff],
    parsed_files: dict[str, ParsedFileResult],
    graph: DependencyGraph,
    workspace: Path | None,
    max_depth: int = 2,
    max_findings: int = 15,
    token_budget: int = 4_000,
) -> list[RootCauseInvestigation]:
    """Inspect surrounding code, callers, and tests within strict depth and token bounds."""
    reports: list[RootCauseInvestigation] = []
    if max_findings <= 0 or token_budget <= 0:
        return reports
    selected = [f for f in findings if f.status.value != "FALSE_POSITIVE"][:max_findings]
    for finding in selected:
        fpath = finding.file_path
        fdiff = diffs_by_path.get(fpath)
        collector = _InvestigationCollector(token_budget)
        evidence: list[InvestigationEvidence] = collector.evidence
        trace: list[str] = []
        depth_used = 0
        lines = _existing_lines(fdiff, fpath, workspace)

        trace.append(f"Inspect affected code at {fpath}:{finding.line_start}-{finding.line_end}.")
        if lines:
            lo = max(0, finding.line_start - 7)
            hi = min(len(lines), finding.line_end + 6)
            context = "\n".join(f"{idx + 1}: {lines[idx]}" for idx in range(lo, hi))
            collector.add(
                InvestigationEvidence(
                    kind="code_context",
                    file_path=fpath,
                    line_start=lo + 1,
                    line_end=max(lo + 1, hi),
                    excerpt=_excerpt(context),
                    relation="surrounding code",
                )
            )

        symbols = parsed_files[fpath].symbols if fpath in parsed_files else []
        enclosing = next(
            (s for s in symbols if s.line_start <= finding.line_start <= s.line_end),
            None,
        )
        if enclosing is not None:
            trace.append(f"Enclosing symbol: {enclosing.kind} {enclosing.name} ({enclosing.line_start}-{enclosing.line_end}).")
            start = max(0, enclosing.line_start - 1)
            end = min(len(lines), enclosing.line_end) if lines else 0
            body = "\n".join(lines[start:end]) if end else enclosing.body_excerpt
            collector.add(
                InvestigationEvidence(
                    kind="enclosing_function",
                    file_path=fpath,
                    line_start=enclosing.line_start,
                    line_end=enclosing.line_end,
                    excerpt=_excerpt(body or enclosing.signature),
                    relation=f"{enclosing.kind} {enclosing.name}",
                )
            )
        elif parsed_files.get(fpath) and parsed_files[fpath].symbols:
            sym = parsed_files[fpath].symbols[0]
            trace.append(f"Inspected nearest changed symbol: {sym.name}.")

        if fdiff is not None:
            hunk = next(
                (
                    h
                    for h in fdiff.hunks
                    if any(
                        ln.new_line is not None and finding.line_start <= ln.new_line <= finding.line_end
                        for ln in h.lines
                    )
                ),
                None,
            )
            if hunk is not None:
                collector.add(
                    InvestigationEvidence(
                        kind="diff_hunk",
                        file_path=fpath,
                        line_start=hunk.new_start,
                        line_end=max(hunk.new_start, hunk.new_start + hunk.new_count - 1),
                        excerpt=_excerpt(hunk.to_patch_text()),
                        relation="changed hunk",
                    )
                )

        callers = graph.callers_of(fpath)
        if callers:
            trace.append(f"Traced {len(callers)} dependent/caller file(s) up to depth {max_depth}.")
        frontier = [fpath]
        visited = {fpath}
        related_files: list[tuple[str, str]] = []
        for depth in range(1, max_depth + 1):
            next_frontier: list[str] = []
            for current in frontier:
                for neighbor in sorted(graph.neighbors(current)):
                    if neighbor in visited:
                        continue
                    visited.add(neighbor)
                    next_frontier.append(neighbor)
                    related_files.append((neighbor, "caller" if neighbor in callers else "dependency"))
            if not next_frontier:
                break
            depth_used = depth
            frontier = next_frontier
        for rel_path, relation in related_files[:6]:
            rel_diff = diffs_by_path.get(rel_path)
            rel_lines = _existing_lines(rel_diff, rel_path, workspace)
            rel_symbols = parsed_files[rel_path].symbols if rel_path in parsed_files else []
            snippet = ""
            if rel_symbols:
                target_symbol = next(
                    (s for s in rel_symbols if s.changed),
                    rel_symbols[0],
                )
                snippet = _excerpt(target_symbol.body_excerpt or target_symbol.signature, 600)
            elif rel_lines:
                snippet = _excerpt("\n".join(f"{i + 1}: {ln}" for i, ln in enumerate(rel_lines[:25])), 600)
            if not snippet:
                continue
            if not collector.add(
                InvestigationEvidence(
                    kind="call_site",
                    file_path=rel_path,
                    line_start=rel_symbols[0].line_start if rel_symbols else 1,
                    line_end=rel_symbols[0].line_end if rel_symbols else min(len(rel_lines), 25),
                    excerpt=snippet,
                    relation=relation,
                )
            ):
                break

        related_tests = _find_related_tests(fpath, graph, workspace)
        trace.append(f"Found {len(related_tests)} related test file(s).")
        for test_path in related_tests[:3]:
            test_diff = diffs_by_path.get(test_path)
            test_lines = _existing_lines(test_diff, test_path, workspace)
            if not test_lines:
                continue
            test_excerpt = _excerpt("\n".join(f"{i + 1}: {ln}" for i, ln in enumerate(test_lines[:30])), 700)
            if not collector.add(
                InvestigationEvidence(
                    kind="related_test",
                    file_path=test_path,
                    line_start=1,
                    line_end=min(len(test_lines), 30),
                    excerpt=test_excerpt,
                    relation="existing test coverage",
                )
            ):
                break

        root_cause = finding.root_cause or finding.description
        impact = finding.impact or finding.why_it_matters
        if related_tests:
            validation = finding.validation_method or (
                "Review the cited lines and call sites, then run: " + ", ".join(related_tests)
            )
        else:
            validation = finding.validation_method or (
                "Review the cited lines and call sites; add a focused regression test before applying a fix."
            )
        trace.append("Validate conclusion against cited snippets and file/line coordinates.")
        has_code = any(e.kind in ("code_context", "enclosing_function", "diff_hunk") for e in evidence)
        verified = finding.verification_state in (
            VerificationState.VERIFIED,
            VerificationState.SCANNER_VERIFIED,
        )
        if has_code and len(evidence) >= 2 and verified:
            status = "VALIDATED"
        elif evidence:
            status = "PARTIAL"
        else:
            status = "INCONCLUSIVE"
        if not finding.root_cause:
            finding.root_cause = sanitize_outbound_markdown(redact_secrets(root_cause))[:2_000]
        if not finding.impact:
            finding.impact = sanitize_outbound_markdown(redact_secrets(impact))[:2_000]
        if not finding.validation_method:
            finding.validation_method = sanitize_outbound_markdown(redact_secrets(validation))[:2_000]
        for test_path in related_tests:
            if test_path not in finding.related_tests:
                finding.related_tests.append(test_path)
        reports.append(
            RootCauseInvestigation(
                investigation_id="inv-" + hashlib.sha256(finding.finding_id.encode()).hexdigest()[:12],
                finding_id=finding.finding_id,
                status=status,  # type: ignore[arg-type]
                title=sanitize_outbound_markdown(finding.title)[:160],
                root_cause=finding.root_cause,
                impact=finding.impact,
                conclusion=(
                    f"{finding.title}: {finding.description[:300]} "
                    f"Evidence items={len(evidence)}, related tests={len(related_tests)}."
                ),
                evidence=evidence,
                trace_steps=trace,
                related_tests=related_tests,
                callers=callers[:12],
                depth_used=depth_used,
                tokens_used=collector.used_tokens,
                token_budget=token_budget,
            )
        )
    return reports
