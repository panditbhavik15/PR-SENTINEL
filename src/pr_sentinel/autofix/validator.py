"""Sandboxed patch validation pipeline with baseline-vs-patched regression comparison."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import yaml

from pr_sentinel.autofix.models import BaselineComparison, ValidationStepResult
from pr_sentinel.autofix.patcher import atomic_write_text, detect_language
from pr_sentinel.autofix.security import build_sandbox_env, check_patch_safety, validate_fix_path
from pr_sentinel.core.redaction import redact_secrets

_IGNORED_COPY_NAMES = frozenset(
    {".git", "node_modules", ".venv", "venv", "__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache", "dist"}
)


def _ignore_copy(directory: str, names: list[str]) -> set[str]:
    del directory
    ignored: set[str] = set()
    for name in names:
        if name in _IGNORED_COPY_NAMES or name == ".env" or name.startswith(".env.") or name.endswith((".pem", ".key")):
            ignored.add(name)
    return ignored


def _run_cmd(argv: list[str], *, cwd: Path, timeout_s: float) -> tuple[int, str, int]:
    t0 = time.monotonic()
    try:
        proc = subprocess.run(
            argv,
            cwd=str(cwd),
            env=build_sandbox_env(),
            capture_output=True,
            text=True,
            timeout=timeout_s,
            shell=False,
            check=False,
        )
        out = redact_secrets(((proc.stdout or "") + "\n" + (proc.stderr or "")).strip())
        return proc.returncode, out[:3_000], max(1, int((time.monotonic() - t0) * 1000))
    except subprocess.TimeoutExpired:
        return 124, f"command timed out after {timeout_s:.1f}s", max(1, int((time.monotonic() - t0) * 1000))
    except OSError as exc:
        return 127, str(exc), max(1, int((time.monotonic() - t0) * 1000))


def _check_lint_syntax(sandbox: Path, rel_path: str, timeout_s: float) -> ValidationStepResult:
    target = sandbox / rel_path
    lang = detect_language(rel_path)
    t0 = time.monotonic()
    if lang == "python":
        rc, out, dur = _run_cmd([sys.executable, "-m", "py_compile", str(target)], cwd=sandbox, timeout_s=timeout_s)
        if rc != 0:
            return ValidationStepResult(step="lint_syntax", status="FAILED", duration_ms=dur, command="python -m py_compile", summary="Python syntax error", error_output=out)
        if shutil.which("ruff") or _py_mod_available("ruff"):
            rc_r, out_r, dur_r = _run_cmd([sys.executable, "-m", "ruff", "check", rel_path], cwd=sandbox, timeout_s=timeout_s)
            if rc_r != 0:
                return ValidationStepResult(step="lint_syntax", status="FAILED", duration_ms=dur + dur_r, command=f"ruff check {rel_path}", summary="Ruff lint failed", error_output=out_r)
            return ValidationStepResult(step="lint_syntax", status="PASSED", duration_ms=dur + dur_r, command=f"py_compile + ruff check {rel_path}", summary="Python syntax and ruff lint passed")
        return ValidationStepResult(step="lint_syntax", status="PASSED", duration_ms=dur, command="python -m py_compile", summary="Python syntax check passed")

    if lang == "javascript":
        if shutil.which("node"):
            rc, out, dur = _run_cmd(["node", "--check", str(target)], cwd=sandbox, timeout_s=timeout_s)
            return ValidationStepResult(
                step="lint_syntax",
                status="PASSED" if rc == 0 else "FAILED",
                duration_ms=dur,
                command=f"node --check {rel_path}",
                summary="JavaScript syntax OK" if rc == 0 else "JavaScript syntax error",
                error_output="" if rc == 0 else out,
            )
        return ValidationStepResult(step="lint_syntax", status="UNAVAILABLE", summary="node not installed")

    if lang == "yaml":
        try:
            yaml.safe_load(target.read_text(encoding="utf-8"))
            return ValidationStepResult(step="lint_syntax", status="PASSED", duration_ms=max(1, int((time.monotonic() - t0) * 1000)), command="yaml.safe_load", summary="YAML parsed safely")
        except Exception as exc:
            return ValidationStepResult(step="lint_syntax", status="FAILED", duration_ms=max(1, int((time.monotonic() - t0) * 1000)), command="yaml.safe_load", summary="YAML parse failed", error_output=str(exc))

    if lang == "json":
        try:
            json.loads(target.read_text(encoding="utf-8"))
            return ValidationStepResult(step="lint_syntax", status="PASSED", duration_ms=max(1, int((time.monotonic() - t0) * 1000)), command="json.loads", summary="JSON parsed cleanly")
        except Exception as exc:
            return ValidationStepResult(step="lint_syntax", status="FAILED", duration_ms=max(1, int((time.monotonic() - t0) * 1000)), command="json.loads", summary="JSON parse failed", error_output=str(exc))

    return ValidationStepResult(step="lint_syntax", status="SKIPPED", summary=f"No built-in syntax checker for {lang}")


def _py_mod_available(mod: str) -> bool:
    import importlib.util

    return importlib.util.find_spec(mod) is not None


def _check_types(sandbox: Path, rel_path: str, timeout_s: float) -> ValidationStepResult:
    lang = detect_language(rel_path)
    if lang == "python" and _py_mod_available("mypy"):
        rc, out, dur = _run_cmd([sys.executable, "-m", "mypy", rel_path], cwd=sandbox, timeout_s=timeout_s)
        return ValidationStepResult(
            step="type_check",
            status="PASSED" if rc == 0 else "FAILED",
            duration_ms=dur,
            command=f"mypy {rel_path}",
            summary="Type check passed" if rc == 0 else "Type check failed",
            error_output="" if rc == 0 else out,
        )
    if lang == "typescript" and shutil.which("tsc"):
        rc, out, dur = _run_cmd(["tsc", "--noEmit"], cwd=sandbox, timeout_s=timeout_s)
        return ValidationStepResult(
            step="type_check",
            status="PASSED" if rc == 0 else "FAILED",
            duration_ms=dur,
            command="tsc --noEmit",
            summary="TypeScript check passed" if rc == 0 else "TypeScript check failed",
            error_output="" if rc == 0 else out,
        )
    return ValidationStepResult(step="type_check", status="UNAVAILABLE", summary=f"Type checker not installed for {lang}")


def _discover_tests(sandbox: Path, rel_path: str) -> list[str] | None:
    if not _py_mod_available("pytest"):
        return None
    tests_dir = sandbox / "tests"
    if not tests_dir.is_dir():
        return None
    stem = Path(rel_path).stem
    matching = [str(p.relative_to(sandbox)) for p in sorted(tests_dir.rglob(f"*{stem}*.py"))]
    if matching:
        return [sys.executable, "-m", "pytest", "-q", *matching[:8]]
    return [sys.executable, "-m", "pytest", "-q"]


def validate_patch_in_sandbox(
    *,
    workspace: Path,
    rel_path: str,
    updated_code: str,
    unified_diff: str,
    allowed_paths: list[str] | None = None,
    protected_paths: list[str] | tuple[str, ...] = (),
    allow_protected: bool = False,
    test_command: list[str] | None = None,
    timeout_s: float = 60.0,
) -> tuple[bool, list[ValidationStepResult], BaselineComparison, list[str], int]:
    """Copy workspace to isolated temp dirs, run baseline vs patched checks, and compare."""
    t_start = time.monotonic()
    steps: list[ValidationStepResult] = []
    safety_issues = check_patch_safety(unified_diff)

    # 1. Permission and containment check before touching any sandbox.
    try:
        validate_fix_path(
            rel_path,
            workspace,
            allowed_paths=allowed_paths,
            protected_paths=protected_paths,
            allow_protected=allow_protected,
        )
    except Exception as exc:
        steps.append(ValidationStepResult(step="apply_patch", status="FAILED", summary="Permission denied", error_output=str(exc)))
        comp = BaselineComparison(baseline_passed=True, patched_passed=False, new_failures=["apply_patch"])
        return False, steps, comp, safety_issues, max(1, int((time.monotonic() - t_start) * 1000))

    with tempfile.TemporaryDirectory(prefix="pr_sentinel_base_") as base_tmp, tempfile.TemporaryDirectory(prefix="pr_sentinel_patch_") as patch_tmp:
        base_dir = Path(base_tmp) / "repo"
        patch_dir = Path(patch_tmp) / "repo"
        shutil.copytree(workspace, base_dir, ignore=_ignore_copy, symlinks=False)
        shutil.copytree(workspace, patch_dir, ignore=_ignore_copy, symlinks=False)

        # Apply patch ONLY inside the isolated sandbox copy.
        t_apply = time.monotonic()
        try:
            target = validate_fix_path(
                rel_path,
                patch_dir,
                allowed_paths=allowed_paths,
                protected_paths=protected_paths,
                allow_protected=allow_protected,
            )
            atomic_write_text(target, updated_code)
            steps.append(
                ValidationStepResult(
                    step="apply_patch",
                    status="PASSED",
                    duration_ms=max(1, int((time.monotonic() - t_apply) * 1000)),
                    summary=f"Applied safely in isolated sandbox: {rel_path}",
                )
            )
        except Exception as exc:
            steps.append(ValidationStepResult(step="apply_patch", status="FAILED", summary="Sandbox patch failed", error_output=str(exc)))
            comp = BaselineComparison(baseline_passed=True, patched_passed=False, new_failures=["apply_patch"])
            return False, steps, comp, safety_issues, max(1, int((time.monotonic() - t_start) * 1000))

        # 2. Formatter / linter / syntax check (baseline vs patched).
        base_lint = _check_lint_syntax(base_dir, rel_path, timeout_s)
        patch_lint = _check_lint_syntax(patch_dir, rel_path, timeout_s)
        steps.append(patch_lint)

        # 3. Type check (baseline vs patched).
        base_type = _check_types(base_dir, rel_path, timeout_s)
        patch_type = _check_types(patch_dir, rel_path, timeout_s)
        steps.append(patch_type)

        # 4. Unit / integration tests (baseline vs patched).
        cmd = test_command or _discover_tests(patch_dir, rel_path)
        base_test_rc = 0
        patch_test_rc = 0
        if cmd:
            base_test_rc, _b_out, _b_dur = _run_cmd(cmd, cwd=base_dir, timeout_s=timeout_s)
            patch_test_rc, p_out, p_dur = _run_cmd(cmd, cwd=patch_dir, timeout_s=timeout_s)
            steps.append(
                ValidationStepResult(
                    step="tests",
                    status="PASSED" if patch_test_rc == 0 else "FAILED",
                    duration_ms=p_dur,
                    command=" ".join(cmd),
                    summary="Tests passed in sandbox" if patch_test_rc == 0 else f"Tests exited {patch_test_rc}",
                    error_output="" if patch_test_rc == 0 else p_out,
                )
            )
        else:
            steps.append(ValidationStepResult(step="tests", status="SKIPPED", summary="No matching test runner or tests directory detected"))

        # 5. Security check.
        steps.append(
            ValidationStepResult(
                step="security",
                status="FAILED" if safety_issues else "PASSED",
                summary="No dangerous regressions in patch" if not safety_issues else f"{len(safety_issues)} safety issue(s)",
                error_output="\n".join(safety_issues),
            )
        )

        # 6. Baseline vs patched comparison (reject ANY new failure!).
        new_failures: list[str] = []
        resolved: list[str] = []
        pre_existing: list[str] = []

        if base_lint.status == "PASSED" and patch_lint.status == "FAILED":
            new_failures.append("lint_syntax")
        elif base_lint.status == "FAILED" and patch_lint.status == "PASSED":
            resolved.append("lint_syntax")
        elif base_lint.status == "FAILED" and patch_lint.status == "FAILED":
            pre_existing.append("lint_syntax")

        if base_type.status == "PASSED" and patch_type.status == "FAILED":
            new_failures.append("type_check")
        elif base_type.status == "FAILED" and patch_type.status == "PASSED":
            resolved.append("type_check")
        elif base_type.status == "FAILED" and patch_type.status == "FAILED":
            pre_existing.append("type_check")

        if cmd:
            if base_test_rc == 0 and patch_test_rc != 0:
                new_failures.append("tests")
            elif base_test_rc != 0 and patch_test_rc == 0:
                resolved.append("tests")
            elif base_test_rc != 0 and patch_test_rc != 0:
                pre_existing.append("tests")

        if safety_issues:
            new_failures.append("security")

        baseline_passed = base_lint.status != "FAILED" and base_type.status != "FAILED" and base_test_rc == 0
        patched_passed = not new_failures and patch_lint.status != "FAILED" and patch_type.status != "FAILED" and not safety_issues
        # If tests failed *newly* or lint/type failed *newly* or patch introduced safety issues -> REJECT!
        if cmd and patch_test_rc != 0 and base_test_rc != 0:
            # Do not falsely pass if the patch still leaves tests broken unless user explicitly overrides.
            patched_passed = False

        comp = BaselineComparison(
            baseline_passed=baseline_passed,
            patched_passed=patched_passed,
            new_failures=new_failures,
            resolved_issues=resolved,
            pre_existing_failures=pre_existing,
        )
        return patched_passed, steps, comp, safety_issues, max(1, int((time.monotonic() - t_start) * 1000))
