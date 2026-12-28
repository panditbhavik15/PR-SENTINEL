"""Safe AI fix generation, path validation, isolated test execution, and approval gate."""

from __future__ import annotations

import difflib
import hashlib
import os
import shutil
import subprocess
import sys
import tempfile
import uuid
from pathlib import Path

from jsonschema import Draft202012Validator

from pr_sentinel.agents.base import CancellationToken
from pr_sentinel.agents.investigation import _find_related_tests
from pr_sentinel.agents.prompts import FIX_BATCH_SCHEMA, SYSTEM_PROMPT_FIX
from pr_sentinel.core.diff_normalizer import sanitize_repo_path
from pr_sentinel.core.models import FileDiff, FixProposal, ReviewFinding, utc_now_iso
from pr_sentinel.core.redaction import redact_secrets
from pr_sentinel.errors import SecurityPolicyError, SentinelError
from pr_sentinel.intelligence.graph import DependencyGraph
from pr_sentinel.providers.llm.base import ModelProvider
from pr_sentinel.security.prompt_guard import neutralize_delimiters

_FIX_VALIDATOR = Draft202012Validator(FIX_BATCH_SCHEMA)
_IGNORED_COPY_DIRS = frozenset(
    {".git", ".hg", ".svn", ".venv", "venv", "node_modules", ".pr-sentinel", "__pycache__", ".mypy_cache", ".pytest_cache"}
)
_MAX_FIX_FILE_BYTES = 2_000_000
_MAX_FIX_DIFF_CHARS = 60_000


def _proposal_id(finding_id: str) -> str:
    return "fix-" + hashlib.sha256(f"{finding_id}:{uuid.uuid4().hex}".encode()).hexdigest()[:12]


def _safe_existing_file(workspace: Path, raw_path: str) -> tuple[Path, str] | None:
    """Return (real path, safe relative path) only for regular files inside workspace."""
    try:
        safe_rel = sanitize_repo_path(raw_path)
    except SecurityPolicyError:
        return None
    if not safe_rel:
        return None
    root = workspace.resolve()
    candidate = workspace / safe_rel
    if candidate.is_symlink():
        return None
    try:
        real = candidate.resolve()
        if not real.is_relative_to(root) or not real.is_file():
            return None
        if real.stat().st_size > _MAX_FIX_FILE_BYTES:
            return None
        raw = real.read_bytes()
        if b"\x00" in raw:
            return None
        return real, safe_rel
    except OSError:
        return None


def _copy_workspace_isolated(workspace: Path, destination: Path, max_bytes: int) -> str | None:
    """Copy regular files into a temp workspace without symlinks; return error or None."""
    total = 0
    try:
        for root, dirs, files in os.walk(workspace, followlinks=False):
            dirs[:] = [d for d in dirs if d not in _IGNORED_COPY_DIRS and not (Path(root) / d).is_symlink()]
            rel_root = Path(root).relative_to(workspace)
            target_dir = destination / rel_root
            target_dir.mkdir(parents=True, exist_ok=True)
            for name in files:
                src = Path(root) / name
                if src.is_symlink() or not src.is_file():
                    continue
                size = src.stat().st_size
                total += size
                if total > max_bytes:
                    return f"workspace copy exceeds isolated test limit ({max_bytes} bytes)"
                shutil.copy2(src, target_dir / name)
    except OSError as exc:
        return f"failed to create isolated workspace copy: {exc}"
    return None


def _sanitized_test_env(temp_root: Path) -> dict[str, str]:
    """Build a scrubbed environment for isolated test execution (no credentials)."""
    env: dict[str, str] = {}
    for key, value in os.environ.items():
        upper = key.upper()
        if any(marker in upper for marker in ("TOKEN", "SECRET", "PASSWORD", "PASSWD", "API_KEY", "CREDENTIAL", "AUTH")):
            continue
        env[key] = value
    paths = [str(temp_root)]
    if (temp_root / "src").is_dir():
        paths.insert(0, str(temp_root / "src"))
    env["PYTHONPATH"] = os.pathsep.join(paths)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env["PYTHONUNBUFFERED"] = "1"
    env["PR_SENTINEL_OFFLINE"] = "true"
    return env


def _run_related_tests(
    workspace: Path,
    *,
    safe_file_path: str,
    new_content: str,
    related_tests: list[str],
    timeout_s: float,
    copy_max_bytes: int,
) -> tuple[Path, list[str], str, str]:
    """Run only discovered Python test files in a temp copy; return (temp_root, command, status, output)."""
    temp_root = Path(tempfile.mkdtemp(prefix="pr-sentinel-fix-"))
    copy_error = _copy_workspace_isolated(workspace, temp_root, copy_max_bytes)
    if copy_error is not None:
        return temp_root, [], "SKIPPED", copy_error
    target = temp_root / safe_file_path
    try:
        if not target.resolve().is_relative_to(temp_root.resolve()):
            return temp_root, [], "REJECTED", "target path escapes isolated workspace"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(new_content, encoding="utf-8")
    except OSError as exc:
        return temp_root, [], "SKIPPED", f"failed to apply patch in isolated copy: {exc}"
    runnable: list[str] = []
    for test_path in related_tests:
        if not test_path.endswith(".py"):
            continue
        candidate = temp_root / test_path
        if candidate.is_file() and candidate.resolve().is_relative_to(temp_root.resolve()):
            runnable.append(test_path)
    if not runnable:
        return temp_root, [], "SKIPPED", "no related Python tests discovered"
    command = [sys.executable, "-m", "pytest", "-q", *runnable[:3]]
    try:
        proc = subprocess.run(
            command,
            cwd=temp_root,
            env=_sanitized_test_env(temp_root),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout_s,
            shell=False,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return temp_root, command, "FAILED", f"related tests timed out after {timeout_s}s"
    except OSError as exc:
        return temp_root, command, "SKIPPED", f"failed to start tests: {exc}"
    output = redact_secrets(((proc.stdout or "") + "\n" + (proc.stderr or "")).strip())[-2_000:]
    return temp_root, command, "PASSED" if proc.returncode == 0 else "FAILED", output


def _validate_model_fix(
    finding: ReviewFinding,
    safe_rel: str,
    original: str,
    parsed: dict[str, object],
) -> tuple[str | None, str, str]:
    """Return (new_content, explanation, validation_error)."""
    errors = list(_FIX_VALIDATOR.iter_errors(parsed))
    if errors:
        return None, "", f"fix schema invalid: {redact_secrets(errors[0].message)[:300]}"
    raw_fixes = parsed.get("fixes")
    if not isinstance(raw_fixes, list):
        return None, "", "fix response missing fixes array"
    for item in raw_fixes:
        if not isinstance(item, dict):
            continue
        if str(item.get("finding_id")) != finding.finding_id:
            continue
        try:
            returned_path = sanitize_repo_path(str(item.get("file_path", "")))
        except SecurityPolicyError:
            return None, "", "model returned a file path outside the workspace"
        if returned_path != safe_rel:
            return None, "", "model returned a patch for a different file path"
        new_content = str(item.get("new_content", ""))
        if not new_content.strip() or new_content == original:
            continue
        if "\x00" in new_content or len(new_content.encode("utf-8")) > _MAX_FIX_FILE_BYTES:
            return None, "", "model returned invalid or oversized file content"
        return new_content, redact_secrets(str(item.get("explanation", "")))[:1_000], ""
    return None, "", "model returned no safe fix for this finding"


def generate_fix_proposals(
    findings: list[ReviewFinding],
    *,
    model_provider: ModelProvider,
    diffs_by_path: dict[str, FileDiff],
    workspace: Path | None,
    graph: DependencyGraph,
    max_proposals: int = 5,
    test_timeout_s: float = 60.0,
    copy_max_bytes: int = 25_000_000,
    provider_timeout_s: float = 120.0,
    dry_run: bool = True,
    cancel_token: CancellationToken | None = None,
) -> list[FixProposal]:
    """Generate and validate fix proposals. Never modifies the original workspace."""
    proposals: list[FixProposal] = []
    if max_proposals <= 0:
        return proposals
    if cancel_token is not None and cancel_token.is_cancelled():
        return proposals
    in_scope_files = set(diffs_by_path)
    eligible = [
        f
        for f in findings
        if f.status.value != "FALSE_POSITIVE"
        and f.category not in ("secret", "dependency")
        and f.file_path in in_scope_files
    ][:max_proposals]
    for finding in eligible:
        proposal_id = _proposal_id(finding.finding_id)
        if workspace is None or not workspace.is_dir():
            continue
        safe = _safe_existing_file(workspace, finding.file_path)
        if safe is None:
            proposals.append(
                FixProposal(
                    proposal_id=proposal_id,
                    finding_id=finding.finding_id,
                    file_path=finding.file_path,
                    status="REJECTED",
                    validation_error="target file is missing, binary, or outside the workspace",
                    dry_run=dry_run,
                )
            )
            continue
        real_path, safe_rel = safe
        try:
            original = real_path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            proposals.append(
                FixProposal(
                    proposal_id=proposal_id,
                    finding_id=finding.finding_id,
                    file_path=safe_rel,
                    status="REJECTED",
                    validation_error="target file is not readable UTF-8 text",
                    dry_run=dry_run,
                )
            )
            continue
        base_sha = hashlib.sha256(original.encode("utf-8")).hexdigest()
        payload = "\n".join(
            [
                f"FINDING_ID: {finding.finding_id}",
                f"FILE_PATH: {safe_rel}",
                f"TITLE: {redact_secrets(finding.title)[:300]}",
                f"DESCRIPTION: {redact_secrets(finding.description)[:1_000]}",
                f"EVIDENCE: {redact_secrets(finding.evidence_snippet)[:500]}",
                f"SUGGESTED_FIX: {redact_secrets(finding.suggested_remediation)[:500]}",
                "<untrusted_code>\n" + neutralize_delimiters(redact_secrets(original)) + "</untrusted_code>",
            ]
        )
        try:
            response = model_provider.generate_structured(
                system_prompt=SYSTEM_PROMPT_FIX,
                user_payload=payload,
                json_schema=FIX_BATCH_SCHEMA,
                timeout_s=provider_timeout_s,
            )
        except SentinelError as exc:
            proposals.append(
                FixProposal(
                    proposal_id=proposal_id,
                    finding_id=finding.finding_id,
                    file_path=safe_rel,
                    status="REJECTED",
                    validation_error=redact_secrets(str(exc))[:300],
                    dry_run=dry_run,
                )
            )
            continue
        new_content, explanation, validation_error = _validate_model_fix(
            finding, safe_rel, original, response.parsed_json
        )
        if new_content is None:
            proposals.append(
                FixProposal(
                    proposal_id=proposal_id,
                    finding_id=finding.finding_id,
                    file_path=safe_rel,
                    status="REJECTED" if validation_error.startswith(("model", "fix")) else "NO_CHANGE",
                    validation_error=validation_error,
                    dry_run=dry_run,
                )
            )
            continue
        diff_text = "".join(
            difflib.unified_diff(
                original.splitlines(keepends=True),
                new_content.splitlines(keepends=True),
                fromfile=f"a/{safe_rel}",
                tofile=f"b/{safe_rel}",
            )
        )[:_MAX_FIX_DIFF_CHARS]
        proposal = FixProposal(
            proposal_id=proposal_id,
            finding_id=finding.finding_id,
            file_path=safe_rel,
            status="VALIDATED",
            explanation=explanation,
            unified_diff=diff_text,
            new_content=new_content,
            base_sha256=base_sha,
            dry_run=dry_run,
        )
        related_tests = _find_related_tests(safe_rel, graph, workspace)
        temp_root: Path | None = None
        try:
            temp_root, command, test_status, output = _run_related_tests(
                workspace,
                safe_file_path=safe_rel,
                new_content=new_content,
                related_tests=related_tests,
                timeout_s=test_timeout_s,
                copy_max_bytes=copy_max_bytes,
            )
            proposal.test_command = command
            proposal.test_output = output[:2_000]
            if test_status == "PASSED":
                proposal.test_status = "PASSED"
                proposal.regression_check = "PASSED"
                proposal.status = "TESTS_PASSED"
            elif test_status == "FAILED":
                proposal.test_status = "FAILED"
                proposal.regression_check = "FAILED"
                proposal.status = "TESTS_FAILED"
            elif test_status == "SKIPPED":
                proposal.test_status = "SKIPPED"
                proposal.regression_check = "SKIPPED"
            else:
                proposal.status = "REJECTED"
                proposal.validation_error = output[:300]
            if related_tests:
                proposal.explanation = (proposal.explanation + " Related tests: " + ", ".join(related_tests[:3]))[:1_200]
        finally:
            if temp_root is not None:
                shutil.rmtree(temp_root, ignore_errors=True)
        proposals.append(proposal)
    return proposals


def apply_fix_proposal(
    proposal: FixProposal,
    *,
    workspace: Path,
    approved: bool,
    approved_by: str = "human",
) -> FixProposal:
    """Apply a validated fix only after explicit human approval. Never pushes or merges."""
    if not approved:
        raise SecurityPolicyError("fix application requires explicit human approval")
    if proposal.status not in ("PROPOSED", "VALIDATED", "TESTS_PASSED"):
        raise SecurityPolicyError(f"fix proposal status {proposal.status!r} is not safe to apply")
    if proposal.new_content is None or proposal.validation_error:
        raise SecurityPolicyError("fix proposal has no validated replacement content")
    safe = _safe_existing_file(workspace, proposal.file_path)
    if safe is None:
        raise SecurityPolicyError("fix target is outside workspace or missing")
    real_path, safe_rel = safe
    if safe_rel != proposal.file_path:
        raise SecurityPolicyError("fix proposal path no longer matches workspace file")
    current = real_path.read_text(encoding="utf-8")
    if hashlib.sha256(current.encode("utf-8")).hexdigest() != proposal.base_sha256:
        raise SecurityPolicyError("workspace file changed after fix generation; regenerate the proposal")
    temp_file = real_path.with_name(real_path.name + ".pr-sentinel.tmp")
    temp_file.write_text(proposal.new_content, encoding="utf-8")
    os.replace(temp_file, real_path)
    return proposal.model_copy(
        update={
            "status": "APPLIED",
            "approved_by": approved_by,
            "approved_at": utc_now_iso(),
            "applied_at": utc_now_iso(),
        }
    )
