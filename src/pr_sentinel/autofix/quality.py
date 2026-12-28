"""Heuristic AI fix quality evaluation (uncalibrated — never presented as a guarantee)."""

from __future__ import annotations

from pr_sentinel.autofix.models import (
    BaselineComparison,
    FixQualityScore,
    RiskLevel,
    ValidationStepResult,
)


def evaluate_fix_quality(
    *,
    original_code: str,
    updated_code: str,
    validation_steps: list[ValidationStepResult],
    baseline: BaselineComparison | None,
    declared_risk: RiskLevel,
    safety_issues: list[str],
    injection_signals: int = 0,
) -> FixQualityScore:
    """Score correctness, tests, security, complexity, regression risk, and uncalibrated confidence."""
    rationale: list[str] = []
    by_step = {s.step: s.status for s in validation_steps}

    # 1. Correctness from syntax/lint/type/patch checks.
    core_steps = [by_step[k] for k in ("apply_patch", "lint_syntax", "type_check") if k in by_step]
    passed_core = sum(1 for st in core_steps if st == "PASSED")
    failed_core = sum(1 for st in core_steps if st == "FAILED")
    if failed_core > 0:
        correctness = max(10.0, 45.0 - failed_core * 20.0)
        rationale.append(f"{failed_core} syntax/lint/type validation step(s) failed.")
    elif core_steps:
        correctness = 75.0 + 20.0 * (passed_core / len(core_steps))
        rationale.append(f"All executed patch/syntax/type checks passed ({passed_core}/{len(core_steps)}).")
    else:
        correctness = 50.0
        rationale.append("No syntax/type checks executed yet.")

    # 2. Test impact.
    test_st = by_step.get("tests")
    if test_st == "PASSED":
        test_impact = 92.0
        rationale.append("Executed unit/integration tests passed without new failures.")
    elif test_st == "FAILED":
        test_impact = 15.0
        rationale.append("Test step failed or introduced regressions.")
    else:
        test_impact = 50.0
        rationale.append("Automated tests unavailable or skipped for this target.")

    # 3. Security impact.
    sec_st = by_step.get("security")
    if safety_issues or sec_st == "FAILED":
        security_impact = 10.0
        rationale.append(f"Security check flagged {len(safety_issues) or 1} concern(s).")
    elif sec_st == "PASSED":
        security_impact = 92.0
        rationale.append("No newly introduced secrets or dangerous patterns detected.")
    else:
        security_impact = 55.0

    # 4. Complexity (smaller localized edits score higher).
    orig_lines = max(1, len(original_code.splitlines()))
    upd_lines = max(1, len(updated_code.splitlines()))
    delta_lines = abs(upd_lines - orig_lines)
    ratio = delta_lines / orig_lines
    complexity_score = max(25.0, min(98.0, 96.0 - min(50.0, ratio * 80.0) - min(20.0, delta_lines * 0.6)))
    rationale.append(f"Patch delta is {delta_lines} line(s) across {orig_lines} original line(s).")

    # 5. Regression risk.
    risk_rank = {"low": 0, "medium": 1, "high": 2, "critical": 3}
    risk: RiskLevel = declared_risk
    if safety_issues or (baseline and baseline.new_failures):
        risk = "critical" if safety_issues else "high"
    elif failed_core > 0 or test_st == "FAILED":
        risk = "high"
    elif delta_lines > 40 and risk_rank[risk] < risk_rank["medium"]:
        risk = "medium"

    # 6. Composite uncalibrated confidence (penalize prompt-injection signals).
    raw_conf = (
        0.35 * correctness
        + 0.25 * test_impact
        + 0.20 * security_impact
        + 0.20 * complexity_score
    )
    if injection_signals > 0:
        raw_conf = max(0.0, raw_conf - min(25.0, injection_signals * 10.0))
        rationale.append(f"Penalized confidence due to {injection_signals} prompt-injection signal(s) in source.")
    if baseline and baseline.new_failures:
        raw_conf = min(raw_conf, 25.0)
        rationale.append(f"New failures vs baseline: {', '.join(baseline.new_failures[:3])}.")

    return FixQualityScore(
        correctness=round(correctness, 1),
        test_impact=round(test_impact, 1),
        security_impact=round(security_impact, 1),
        complexity_score=round(complexity_score, 1),
        regression_risk=risk,
        confidence_score=round(max(0.0, min(100.0, raw_conf)), 1),
        uncalibrated_estimate=True,
        rationale=rationale,
    )
