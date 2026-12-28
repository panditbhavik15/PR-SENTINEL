"""Explainable configurable finding prioritization engine (P0-P3)."""

from __future__ import annotations

import fnmatch
import hashlib
import re
from typing import Any, Literal

from pr_sentinel.autonomous.models import PrioritizedFinding
from pr_sentinel.config import AutonomousConfig
from pr_sentinel.core.models import ReviewFinding

_EXPLOIT_CWES = frozenset({"CWE-78", "CWE-89", "CWE-94", "CWE-95", "CWE-502", "CWE-798", "CWE-295"})


def finding_fingerprint(finding: ReviewFinding) -> str:
    """Stable content fingerprint used to distinguish new regressions from existing debt."""
    norm_title = re.sub(r"\s+", " ", finding.title.strip().lower())
    ev = re.sub(r"\s+", " ", finding.evidence_snippet.strip())[:80]
    raw = f"{finding.file_path}:{finding.category}:{norm_title}:{ev}".encode()
    return "fp-" + hashlib.sha256(raw).hexdigest()[:20]


class PrioritizationEngine:
    """Scores findings using severity, exploitability, business impact, change size, regression, and owner rules."""

    def __init__(self, config: AutonomousConfig | None = None) -> None:
        self.config = config or AutonomousConfig()

    def _business_multiplier(self, file_path: str) -> float:
        low = file_path.lower()
        mult = 1.0
        for key, weight in self.config.priority_path_weights.items():
            if key.lower() in low:
                mult = max(mult, float(weight))
        return mult

    def _custom_rule_bonus(self, finding: ReviewFinding) -> float:
        bonus = 0.0
        for rule in self.config.custom_priority_rules:
            if not isinstance(rule, dict):
                continue
            pat = str(rule.get("path_glob", "")).strip()
            cat = str(rule.get("category", "")).strip()
            if pat and not fnmatch.fnmatch(finding.file_path, pat):
                continue
            if cat and finding.category != cat:
                continue
            raw_bonus = rule.get("score_bonus", 0.0)
            if isinstance(raw_bonus, bool) or not isinstance(raw_bonus, (int, float, str)):
                continue
            try:
                bonus += float(raw_bonus)
            except ValueError:
                continue
        return bonus

    def prioritize(
        self,
        findings: list[ReviewFinding],
        *,
        changed_lines_total: int = 0,
        previous_fingerprints: set[str] | None = None,
        regression_files: set[str] | None = None,
    ) -> list[PrioritizedFinding]:
        prev = previous_fingerprints or set()
        reg_files = regression_files or set()
        results: list[PrioritizedFinding] = []
        size_factor = min(8.0, changed_lines_total / 50.0) if changed_lines_total > 0 else 0.0

        for f in findings:
            fp = finding_fingerprint(f)
            sev_pts = float(self.config.priority_severity_weights.get(f.severity, 10.0))
            exploit_pts = 0.0
            if f.category in ("security", "secret"):
                exploit_pts += 16.0
            elif f.category == "dependency":
                exploit_pts += 10.0
            if (f.cwe_id or "") in _EXPLOIT_CWES:
                exploit_pts += 8.0

            conf_pts = {"high": 12.0, "medium": 8.0, "low": 4.0}.get(f.confidence_label, 4.0)
            if f.provenance.value == "CONFIRMED_SCANNER_FINDING":
                conf_pts += 4.0

            is_new = fp not in prev
            reg_pts = 8.0 if (is_new or f.file_path in reg_files) else 2.0
            biz_mult = self._business_multiplier(f.file_path)
            rule_bonus = self._custom_rule_bonus(f)

            raw_score = (sev_pts + exploit_pts + conf_pts + size_factor + reg_pts + rule_bonus) * biz_mult
            score = round(max(0.0, min(100.0, raw_score)), 1)
            tier: Literal["P0", "P1", "P2", "P3"]
            if score >= 80.0:
                tier = "P0"
            elif score >= 60.0:
                tier = "P1"
            elif score >= 35.0:
                tier = "P2"
            else:
                tier = "P3"

            breakdown: dict[str, Any] = {
                "severity": round(sev_pts, 1),
                "exploitability": round(exploit_pts, 1),
                "confidence_evidence": round(conf_pts, 1),
                "change_size": round(size_factor, 1),
                "regression_probability": round(reg_pts, 1),
                "business_multiplier": round(biz_mult, 2),
                "owner_rule_bonus": round(rule_bonus, 1),
            }
            results.append(
                PrioritizedFinding(
                    finding=f,
                    fingerprint=fp,
                    priority_score=score,
                    priority_tier=tier,
                    status="new" if is_new else "persisting_debt",
                    score_breakdown=breakdown,
                )
            )
        results.sort(key=lambda item: item.priority_score, reverse=True)
        return results
