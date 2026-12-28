"""Deterministic mock ModelProvider for offline testing, CI, and reproducible pipeline benchmarks."""

from __future__ import annotations

import json
import re
import time
from typing import Any

from pr_sentinel.core.batcher import estimate_tokens
from pr_sentinel.errors import ModelOutputError, ModelTimeoutError, ModelUnavailableError
from pr_sentinel.providers.llm.base import ProviderHealth, StructuredModelResponse, TokenCount

# Deterministic pattern checks used strictly by the *mock* provider so offline tests
# and E2E fixture workflows exercise the full finding/evidence/dedup/SARIF pipeline
# without pretending to be a real neural LLM.
_MOCK_RULES: tuple[tuple[str, str, str, str, re.Pattern[str], str], ...] = (
    (
        "security",
        "Potential SQL query built via string formatting",
        "critical",
        "CWE-89",
        re.compile(r"(?i)(execute\s*\(\s*f[\"'].*SELECT|execute\s*\(.*%\s*\(|SELECT\s+.*\+\s*[A-Za-z_])"),
        "Use parameterized queries instead of interpolating untrusted values into SQL strings.",
    ),
    (
        "security",
        "Dynamic command execution with shell=True",
        "high",
        "CWE-78",
        re.compile(r"subprocess\.(?:run|Popen|call)\([^)]*shell\s*=\s*True"),
        "Pass an argv list with shell=False and validate arguments.",
    ),
    (
        "runtime_bug",
        "Possible unsafe eval/exec on dynamic input",
        "high",
        "CWE-95",
        re.compile(r"\b(?:eval|exec)\s*\("),
        "Avoid eval/exec; use ast.literal_eval or explicit dispatch maps.",
    ),
    (
        "error_handling",
        "Bare except clause may swallow failures silently",
        "medium",
        "",
        re.compile(r"^\s*except\s*:\s*$"),
        "Catch specific exception types and log or handle them explicitly.",
    ),
    (
        "type_null",
        "Unsafe comparison to None using == instead of 'is'",
        "low",
        "",
        re.compile(r"(?:==|!=)\s*None\b"),
        "Use 'is None' or 'is not None' to avoid custom __eq__ surprises.",
    ),
    (
        "configuration",
        "TLS verification disabled (verify=False)",
        "high",
        "CWE-295",
        re.compile(r"\bverify\s*=\s*False\b"),
        "Enable TLS certificate verification (verify=True) or pass a trusted CA bundle.",
    ),
    (
        "security",
        "Insecure YAML deserialization (yaml.load without SafeLoader)",
        "high",
        "CWE-502",
        re.compile(r"yaml\.load\s*\((?![^)]*SafeLoader)"),
        "Use yaml.safe_load() instead of yaml.load() to prevent arbitrary object deserialization.",
    ),
    (
        "performance",
        "Loop indexing via range(len(...)) may obscure iteration or add overhead",
        "low",
        "",
        re.compile(r"\bfor\s+\w+\s+in\s+range\s*\(\s*len\s*\("),
        "Prefer iterating directly or using enumerate() for clarity and lower overhead.",
    ),
)


class MockModelProvider:
    """Offline deterministic provider supporting configurable failure modes for tests."""

    provider_id = "mock"
    is_external_egress = False

    def __init__(
        self,
        *,
        model_name: str = "mock-deterministic-v1",
        max_context_tokens: int = 8_192,
        fail_unavailable: bool = False,
        fail_timeout: bool = False,
        return_malformed: bool = False,
        fail_first_n: int = 0,
        canned_findings: list[dict[str, Any]] | None = None,
    ) -> None:
        self.model_name = model_name
        self.max_context_tokens = max_context_tokens
        self.fail_unavailable = fail_unavailable
        self.fail_timeout = fail_timeout
        self.return_malformed = return_malformed
        self.fail_first_n = fail_first_n
        self.canned_findings = canned_findings
        self.calls = 0

    def count_tokens(self, text: str) -> TokenCount:
        return TokenCount(tokens=estimate_tokens(text), estimated=True)

    def healthcheck(self) -> ProviderHealth:
        if self.fail_unavailable:
            return ProviderHealth(False, self.provider_id, self.model_name, "mock configured unavailable")
        return ProviderHealth(True, self.provider_id, self.model_name, "deterministic offline mock ready")

    def generate_structured(
        self,
        *,
        system_prompt: str,
        user_payload: str,
        json_schema: dict[str, Any],
        timeout_s: float,
    ) -> StructuredModelResponse:
        del timeout_s
        t0 = time.monotonic()
        self.calls += 1

        if self.fail_unavailable:
            raise ModelUnavailableError("mock model unavailable")
        if self.fail_timeout:
            raise ModelTimeoutError("mock model timed out")
        if self.calls <= self.fail_first_n:
            raise ModelTimeoutError(f"mock transient failure {self.calls}/{self.fail_first_n}")
        if self.return_malformed:
            raise ModelOutputError("mock returned invalid JSON")

        if "PR_SENTINEL_AUTOFIX_REQUEST" in user_payload:
            parsed = self._generate_mock_autofix(user_payload)
            raw = json.dumps(parsed)
            elapsed_ms = max(1, int((time.monotonic() - t0) * 1000))
            return StructuredModelResponse(
                raw_text=raw,
                parsed_json=parsed,
                tokens_in=estimate_tokens(user_payload),
                tokens_out=estimate_tokens(raw),
                latency_ms=elapsed_ms,
                tokens_estimated=True,
            )
        findings: list[dict[str, Any]] = []
        if json_schema.get("title") == "PR Sentinel Fix Proposal Batch" or "FIX GENERATION" in system_prompt:
            parsed = {"fixes": self._mock_fix(user_payload)}
        elif self.canned_findings is not None:
            findings = list(self.canned_findings)
        else:
            role_match = re.search(r"AGENT ROLE:\s*([a-z_]+)", system_prompt)
            role = role_match.group(1) if role_match else None
            if self.canned_findings is not None:
                findings = list(self.canned_findings)
            else:
                findings = self._scan_payload(user_payload, role=role)
            parsed = {"findings": findings}
        raw = json.dumps(parsed)
        elapsed_ms = max(1, int((time.monotonic() - t0) * 1000))
        return StructuredModelResponse(
            raw_text=raw,
            parsed_json=parsed,
            tokens_in=estimate_tokens(user_payload),
            tokens_out=estimate_tokens(raw),
            latency_ms=elapsed_ms,
            tokens_estimated=True,
        )

    _ROLE_CATEGORIES: dict[str, set[str]] = {
        "security": {"security", "secret", "dependency"},
        "bug_detection": {"runtime_bug", "logic_error", "type_null", "race_condition", "error_handling"},
        "architecture": {"architecture", "api_misuse", "regression", "cross_file"},
        "performance": {"performance", "resource_memory"},
        "test_quality": {"test_quality", "maintainability", "regression"},
    }

    @staticmethod
    def _mock_fix(user_payload: str) -> list[dict[str, Any]]:
        """Small deterministic fix for the mock provider: normalize None comparisons only."""
        id_match = re.search(r"^FINDING_ID:\s*(\S+)", user_payload, re.MULTILINE)
        path_match = re.search(r"^FILE_PATH:\s*(\S+)", user_payload, re.MULTILINE)
        code_match = re.search(r"<untrusted_code>\n(.*?)</untrusted_code>", user_payload, re.DOTALL)
        if not id_match or not path_match or not code_match:
            return []
        original = code_match.group(1)
        fixed = re.sub(r"(==)\s*None\b", "is None", original)
        fixed = re.sub(r"(!=)\s*None\b", "is not None", fixed)
        if fixed == original:
            return []
        return [
            {
                "finding_id": id_match.group(1),
                "file_path": path_match.group(1),
                "new_content": fixed,
                "explanation": "[mock-deterministic] Use identity comparison for None.",
            }
        ]

    def _scan_payload(self, user_payload: str, *, role: str | None = None) -> list[dict[str, Any]]:
        results: list[dict[str, Any]] = []
        allowed_categories = self._ROLE_CATEGORIES.get(role) if role else None
        current_file = ""
        current_line = 0
        hunk_re = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,\d+)? @@")
        file_re = re.compile(r"^### FILE:\s+(\S+)")
        seen_keys: set[tuple[str, int, str]] = set()

        # Detect cross-file digest mode (simple deterministic check for renamed/removed params).
        if (
            (allowed_categories is None or "architecture" in allowed_categories)
            and ('"contract_digests"' in user_payload or "CROSS-FILE DIGESTS:" in user_payload)
        ):
            lines = user_payload.splitlines()
            if "require_role" in user_payload and "verify_user(" in user_payload:
                digest_files = re.findall(r'"file_path"\s*:\s*"([^"]+)"', user_payload)
                if len(digest_files) >= 2:
                    results.append(
                        {
                            "category": "cross_file",
                            "title": "Potential cross-file signature mismatch on verify_user",
                            "description": (
                                "Mock cross-file analyzer flagged verify_user interface change alongside caller module; "
                                "verify parameter compatibility manually."
                            ),
                            "file_path": digest_files[0],
                            "line_start": 1,
                            "line_end": 1,
                            "evidence_snippet": "verify_user",
                            "why_it_matters": "Calling a changed signature with stale arguments raises TypeError at runtime.",
                            "severity": "high",
                            "confidence_label": "low",
                            "suggested_remediation": "Align caller arguments with the updated function signature.",
                            "requires_manual_verification": True,
                        }
                    )
            del lines

        for line in user_payload.splitlines():
            fm = file_re.match(line)
            if fm:
                current_file = fm.group(1)
                current_line = 0
                continue
            hm = hunk_re.match(line)
            if hm:
                current_line = int(hm.group(1))
                continue
            if line.startswith(" ") and current_file:
                current_line += 1
                continue
            if line.startswith("-") and not line.startswith("---"):
                continue
            if line.startswith("+") and not line.startswith("+++") and current_file:
                code = line[1:]
                for cat, title, sev, cwe, pattern, fix in _MOCK_RULES:
                    if allowed_categories is not None and cat not in allowed_categories:
                        continue
                    if pattern.search(code):
                        key = (current_file, max(1, current_line), title)
                        if key in seen_keys:
                            continue
                        seen_keys.add(key)
                        entry: dict[str, Any] = {
                            "category": cat,
                            "title": title,
                            "description": f"[mock-deterministic] Pattern match in added line: {title}.",
                            "file_path": current_file,
                            "line_start": max(1, current_line),
                            "line_end": max(1, current_line),
                            "evidence_snippet": code.strip()[:200],
                            "why_it_matters": "Flagged pattern commonly causes security vulnerabilities or runtime bugs.",
                            "severity": sev,
                            "confidence_label": "medium" if sev in ("critical", "high") else "low",
                            "suggested_remediation": fix,
                            "requires_manual_verification": cat == "security",
                        }
                        if cwe:
                            entry["cwe_id"] = cwe
                        results.append(entry)
                current_line += 1
        return results

    def _generate_mock_autofix(self, user_payload: str) -> dict[str, Any]:
        """Deterministic offline fix generator for unit/E2E testing (not a real LLM)."""
        m_file = re.search(r"TARGET_FILE:\s*(.+)", user_payload)
        file_path = m_file.group(1).strip() if m_file else "unknown.py"
        m_code = re.search(r"<target_file_content>\n([\s\S]*?)\n</target_file_content>", user_payload)
        original = m_code.group(1) if m_code else ""
        updated = original
        notes: list[str] = []
        risk = "low"

        if "yaml.load(" in updated and "SafeLoader" not in updated:
            updated = re.sub(r"\byaml\.load\s*\(", "yaml.safe_load(", updated)
            notes.append("Replaced unsafe yaml.load() with yaml.safe_load() (CWE-502).")
            risk = "low"
        if "shell=True" in updated:
            updated = re.sub(r",\s*shell\s*=\s*True", ", shell=False", updated)
            updated = re.sub(r"shell\s*=\s*True", "shell=False", updated)
            notes.append("Changed shell=True to shell=False to mitigate command injection (CWE-78).")
            risk = "medium"
        if "verify=False" in updated:
            updated = re.sub(r"\bverify\s*=\s*False\b", "verify=True", updated)
            notes.append("Enabled TLS certificate verification (verify=True, CWE-295).")
            risk = "low"
        if "== None" in updated or "!= None" in updated:
            updated = re.sub(r"==\s*None\b", "is None", updated)
            updated = re.sub(r"!=\s*None\b", "is not None", updated)
            notes.append("Replaced equality None checks with identity checks ('is None' / 'is not None').")
        if re.search(r"(?m)^\s*except\s*:\s*$", updated):
            updated = re.sub(r"(?m)^(\s*)except\s*:\s*$", r"\1except Exception:", updated)
            notes.append("Narrowed bare except clause to 'except Exception:' to avoid swallowing BaseException.")
        if file_path.endswith(".py") and re.search(r"\beval\s*\(", updated):
            if "import ast" not in updated:
                updated = "import ast\n" + updated
            updated = re.sub(r"\beval\s*\(", "ast.literal_eval(", updated)
            notes.append("Replaced unsafe eval() with ast.literal_eval() (CWE-95).")
            risk = "medium"
        if file_path.endswith((".js", ".jsx", ".ts", ".tsx")) and re.search(r"\bvar\s+", updated):
            updated = re.sub(r"\bvar\s+", "const ", updated)
            notes.append("Replaced function-scoped 'var' declaration with block-scoped 'const'.")
        if file_path.endswith((".js", ".jsx", ".ts", ".tsx")) and " == " in updated:
            updated = updated.replace(" == ", " === ")
            notes.append("Replaced loose equality '==' with strict equality '==='.")

        if not notes:
            updated = original
            notes.append("No deterministic mock rewrite rule matched; use a real LLM provider for general fixes.")

        return {
            "root_cause": "[mock-deterministic] " + " ".join(notes),
            "rationale": "Minimal targeted remediation generated by the deterministic offline mock provider.",
            "risk_level": risk,
            "risk_reasons": ["Verify behavior against tests; generated by offline deterministic mock rules."],
            "updated_code": updated,
            "affected_files": [file_path],
        }
