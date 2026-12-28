"""Safe subprocess adapters for Gitleaks, OSV-Scanner, and Opengrep/Semgrep-CE."""

from __future__ import annotations

import hashlib
import json
import re
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any

from pr_sentinel.core.diff_normalizer import sanitize_repo_path
from pr_sentinel.core.models import (
    FileDiff,
    FindingCategory,
    ProvenanceLabel,
    ReviewFinding,
    Severity,
    VerificationState,
)
from pr_sentinel.core.redaction import redact_secrets
from pr_sentinel.errors import SecurityPolicyError
from pr_sentinel.security.base import ScannerInfo, ScannerRunResult


def _stable_id(tool: str, rule_id: str, path: str, line: int) -> str:
    raw = f"{tool}:{rule_id}:{path}:{line}".encode()
    return "sec-" + hashlib.sha256(raw).hexdigest()[:14]


def _run_subprocess(argv: list[str], *, cwd: Path, timeout_s: float) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        argv,
        cwd=str(cwd),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout_s,
        shell=False,
        check=False,
    )


def _parse_int(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _normalize_scanner_path(
    raw: Any, workspace: Path, *, allowed: set[str] | None = None
) -> str | None:
    """Normalize a scanner-reported path; reject absolute/escaping paths and non-targets."""
    if not isinstance(raw, str) or not raw.strip() or "\x00" in raw:
        return None
    candidate = raw.strip().replace("\\", "/")
    try:
        if candidate.startswith("/") or re.match(r"^[A-Za-z]:/", candidate):
            root = workspace.resolve()
            resolved = Path(candidate).resolve()
            if not resolved.is_relative_to(root):
                return None
            rel = resolved.relative_to(root).as_posix()
        else:
            rel = sanitize_repo_path(candidate)
    except (OSError, ValueError, SecurityPolicyError):
        return None
    if not rel:
        return None
    if allowed is not None and rel not in allowed:
        return None
    return rel


def _detect_binary(tool_name: str, binary_name: str, license_note: str) -> ScannerInfo:
    exe = shutil.which(binary_name)
    if not exe:
        return ScannerInfo(tool_name=tool_name, installed=False, license_note=license_note)
    version = "unknown"
    try:
        proc = subprocess.run(
            [exe, "--version"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=5,
            shell=False,
            check=False,
        )
        out = (proc.stdout or proc.stderr).strip().splitlines()
        if out:
            version = out[0][:80]
    except (OSError, subprocess.SubprocessError):
        pass
    return ScannerInfo(tool_name=tool_name, installed=True, version=version, path=exe, license_note=license_note)


class GitleaksAdapter:
    """MIT-licensed secret detector wrapper (scans files incl. LLM-excluded sensitive files)."""

    tool_name = "gitleaks"

    def detect(self) -> ScannerInfo:
        return _detect_binary(self.tool_name, "gitleaks", "MIT License")

    def scan(self, workspace: Path | None, target_files: list[str], *, timeout_s: float) -> ScannerRunResult:
        info = self.detect()
        if not info.installed or not info.path:
            return ScannerRunResult(self.tool_name, "none", "NOT_INSTALLED", error_summary="gitleaks binary not found")
        if workspace is None or not workspace.is_dir():
            return ScannerRunResult(self.tool_name, info.version, "SKIPPED", error_summary="no local workspace directory")
        t0 = time.monotonic()
        argv = [info.path, "dir", "--no-banner", "--redact", "--report-format", "json", "--report-path", "-", "--", str(workspace)]
        try:
            proc = _run_subprocess(argv, cwd=workspace, timeout_s=timeout_s)
        except subprocess.TimeoutExpired:
            return ScannerRunResult(
                self.tool_name, info.version, "DEGRADED", int((time.monotonic() - t0) * 1000), error_summary="timeout"
            )
        except OSError as exc:
            return ScannerRunResult(self.tool_name, info.version, "FAILED", error_summary=str(exc))

        duration = int((time.monotonic() - t0) * 1000)
        if proc.returncode not in (0, 1):
            return ScannerRunResult(
                self.tool_name, info.version, "FAILED", duration, error_summary=redact_secrets((proc.stderr or "")[:300])
            )
        try:
            raw_items = json.loads(proc.stdout) if proc.stdout.strip() else []
        except (json.JSONDecodeError, ValueError) as exc:
            return ScannerRunResult(self.tool_name, info.version, "FAILED", duration, error_summary=f"invalid JSON: {exc}")
        if not isinstance(raw_items, list):
            return ScannerRunResult(
                self.tool_name, info.version, "FAILED", duration, error_summary="invalid JSON structure: expected array"
            )

        findings: list[ReviewFinding] = []
        malformed = 0
        allowed = set(target_files) if target_files else None
        for item in raw_items:
            if not isinstance(item, dict):
                malformed += 1
                continue
            fpath = _normalize_scanner_path(item.get("File"), workspace, allowed=allowed)
            if fpath is None:
                continue
            start_ln = _parse_int(item.get("StartLine", 1))
            if start_ln is None:
                malformed += 1
                continue
            ln = max(1, start_ln)
            end_ln = _parse_int(item.get("EndLine", ln))
            end_ln = max(ln, end_ln if end_ln is not None else ln)
            rule_id = str(item.get("RuleID", "gitleaks-secret"))[:120]
            findings.append(
                ReviewFinding(
                    finding_id=_stable_id(self.tool_name, rule_id, fpath, ln),
                    category="secret",
                    title=f"Potential secret detected ({rule_id})",
                    description=redact_secrets(str(item.get("Description", "Hardcoded credential pattern matched."))),
                    file_path=fpath,
                    line_start=ln,
                    line_end=end_ln,
                    evidence_snippet=redact_secrets(str(item.get("Match", "[REDACTED]")))[:200],
                    why_it_matters="Committed secrets expose accounts, APIs, or signing keys if leaked in Git history.",
                    severity="critical",
                    confidence_label="high",
                    confidence_basis="deterministic_rule",
                    suggested_remediation="Revoke/rotate the credential and load it from a secret manager or env var.",
                    provenance=ProvenanceLabel.CONFIRMED_SCANNER_FINDING,
                    verification_state=VerificationState.SCANNER_VERIFIED,
                    source_tools=[self.tool_name],
                    rule_id=rule_id,
                    cwe_id="CWE-798",
                )
            )
        status: str = "DEGRADED" if malformed else "SCANNED"
        error = f"skipped {malformed} malformed finding entry(ies)" if malformed else ""
        return ScannerRunResult(self.tool_name, info.version, "SCANNED" if status == "SCANNED" else "DEGRADED", duration, "gitleaks-default", findings, error)


class OsvScannerAdapter:
    """Apache-2.0 dependency vulnerability scanner wrapper (scans lockfiles too!)."""

    tool_name = "osv-scanner"

    def detect(self) -> ScannerInfo:
        return _detect_binary(self.tool_name, "osv-scanner", "Apache-2.0")

    def scan(self, workspace: Path | None, target_files: list[str], *, timeout_s: float) -> ScannerRunResult:
        del target_files
        info = self.detect()
        if not info.installed or not info.path:
            return ScannerRunResult(self.tool_name, "none", "NOT_INSTALLED", error_summary="osv-scanner binary not found")
        if workspace is None or not workspace.is_dir():
            return ScannerRunResult(self.tool_name, info.version, "SKIPPED", error_summary="no local workspace directory")
        t0 = time.monotonic()
        argv = [info.path, "scan", "--format", "json", "--", str(workspace)]
        try:
            proc = _run_subprocess(argv, cwd=workspace, timeout_s=timeout_s)
        except subprocess.TimeoutExpired:
            return ScannerRunResult(
                self.tool_name, info.version, "DEGRADED", int((time.monotonic() - t0) * 1000), error_summary="timeout"
            )
        except OSError as exc:
            return ScannerRunResult(self.tool_name, info.version, "FAILED", error_summary=str(exc))

        duration = int((time.monotonic() - t0) * 1000)
        if proc.returncode not in (0, 1):
            return ScannerRunResult(
                self.tool_name, info.version, "FAILED", duration, error_summary=redact_secrets((proc.stderr or "")[:300])
            )
        try:
            doc = json.loads(proc.stdout) if proc.stdout.strip() else {}
        except (json.JSONDecodeError, ValueError) as exc:
            return ScannerRunResult(self.tool_name, info.version, "FAILED", duration, error_summary=f"invalid JSON: {exc}")
        if not isinstance(doc, dict):
            return ScannerRunResult(
                self.tool_name, info.version, "FAILED", duration, error_summary="invalid JSON structure: expected object"
            )
        results_raw = doc.get("results", [])
        if not isinstance(results_raw, list):
            return ScannerRunResult(
                self.tool_name, info.version, "FAILED", duration, error_summary="invalid JSON structure: results must be an array"
            )

        findings: list[ReviewFinding] = []
        malformed = 0
        for result in results_raw:
            if not isinstance(result, dict):
                malformed += 1
                continue
            raw_source = result.get("source")
            source: dict[str, Any] = raw_source if isinstance(raw_source, dict) else {}
            src_path = _normalize_scanner_path(source.get("path"), workspace) or "dependencies"
            raw_packages = result.get("packages")
            packages: list[Any] = raw_packages if isinstance(raw_packages, list) else []
            for pkg in packages:
                if not isinstance(pkg, dict):
                    malformed += 1
                    continue
                raw_pkg_info = pkg.get("package")
                pkg_info: dict[str, Any] = raw_pkg_info if isinstance(raw_pkg_info, dict) else {}
                pkg_name = str(pkg_info.get("name", "unknown"))[:120]
                pkg_ver = str(pkg_info.get("version", ""))[:80]
                raw_vulns = pkg.get("vulnerabilities")
                vulns: list[Any] = raw_vulns if isinstance(raw_vulns, list) else []
                for vuln in vulns:
                    if not isinstance(vuln, dict):
                        malformed += 1
                        continue
                    vid = str(vuln.get("id", "OSV-UNKNOWN"))[:80]
                    findings.append(
                        ReviewFinding(
                            finding_id=_stable_id(self.tool_name, vid, src_path, 1),
                            category="dependency",
                            title=f"Vulnerable dependency {pkg_name}@{pkg_ver} ({vid})",
                            description=redact_secrets(str(vuln.get("summary") or vuln.get("details") or vid))[:500],
                            file_path=src_path or "dependencies",
                            line_start=1,
                            line_end=1,
                            evidence_snippet=f"{pkg_name}=={pkg_ver}",
                            why_it_matters="Known vulnerable dependencies can introduce exploitable flaws into builds.",
                            severity="high",
                            confidence_label="high",
                            confidence_basis="deterministic_rule",
                            suggested_remediation=f"Upgrade {pkg_name} to a patched release listed under {vid}.",
                            provenance=ProvenanceLabel.CONFIRMED_SCANNER_FINDING,
                            verification_state=VerificationState.SCANNER_VERIFIED,
                            source_tools=[self.tool_name],
                            rule_id=vid,
                        )
                    )
        if malformed:
            return ScannerRunResult(
                self.tool_name,
                info.version,
                "DEGRADED",
                duration,
                "osv-db",
                findings,
                f"skipped {malformed} malformed finding entry(ies)",
            )
        return ScannerRunResult(self.tool_name, info.version, "SCANNED", duration, "osv-db", findings)


class OpengrepAdapter:
    """LGPL-2.1 Opengrep (or Semgrep CE engine with USER-SUPPLIED rules only — RS-012)."""

    tool_name = "opengrep"

    def __init__(self, *, rules_path: str | None = None, binary: str = "opengrep") -> None:
        self.rules_path = rules_path
        self.binary = binary

    def detect(self) -> ScannerInfo:
        return _detect_binary(
            self.tool_name,
            self.binary,
            "LGPL-2.1 engine; never bundle Semgrep Rules License v1.0",
        )

    def scan(self, workspace: Path | None, target_files: list[str], *, timeout_s: float) -> ScannerRunResult:
        info = self.detect()
        if not info.installed or not info.path:
            return ScannerRunResult(
                self.tool_name, "none", "NOT_INSTALLED", error_summary=f"{self.binary} binary not found"
            )
        if not self.rules_path:
            return ScannerRunResult(
                self.tool_name,
                info.version,
                "SKIPPED",
                error_summary="no user-supplied license-verified rules_path configured (RS-012)",
            )
        if not Path(self.rules_path).expanduser().exists():
            return ScannerRunResult(
                self.tool_name,
                info.version,
                "SKIPPED",
                error_summary="configured rules_path does not exist",
            )
        if workspace is None or not workspace.is_dir():
            return ScannerRunResult(self.tool_name, info.version, "SKIPPED", error_summary="no local workspace directory")
        t0 = time.monotonic()
        argv = [info.path, "scan", "--config", self.rules_path, "--json", "--quiet", "--", *target_files[:500]]
        try:
            proc = _run_subprocess(argv, cwd=workspace, timeout_s=timeout_s)
        except subprocess.TimeoutExpired:
            return ScannerRunResult(
                self.tool_name, info.version, "DEGRADED", int((time.monotonic() - t0) * 1000), error_summary="timeout"
            )
        except OSError as exc:
            return ScannerRunResult(self.tool_name, info.version, "FAILED", error_summary=str(exc))

        duration = int((time.monotonic() - t0) * 1000)
        if proc.returncode not in (0, 1):
            return ScannerRunResult(
                self.tool_name, info.version, "FAILED", duration, error_summary=redact_secrets((proc.stderr or "")[:300])
            )
        try:
            doc: Any = json.loads(proc.stdout) if proc.stdout.strip() else {}
        except (json.JSONDecodeError, ValueError) as exc:
            return ScannerRunResult(self.tool_name, info.version, "FAILED", duration, error_summary=f"invalid JSON: {exc}")
        if not isinstance(doc, dict):
            return ScannerRunResult(
                self.tool_name, info.version, "FAILED", duration, error_summary="invalid JSON structure: expected object"
            )
        results_raw = doc.get("results", [])
        if not isinstance(results_raw, list):
            return ScannerRunResult(
                self.tool_name, info.version, "FAILED", duration, error_summary="invalid JSON structure: results must be an array"
            )

        sev_map: dict[str, Severity] = {"ERROR": "high", "WARNING": "medium", "INFO": "low"}
        findings: list[ReviewFinding] = []
        malformed = 0
        allowed = set(target_files) if target_files else None
        for item in results_raw:
            if not isinstance(item, dict):
                malformed += 1
                continue
            fpath = _normalize_scanner_path(item.get("path"), workspace, allowed=allowed)
            if fpath is None:
                continue
            raw_start = item.get("start")
            start: dict[str, Any] = raw_start if isinstance(raw_start, dict) else {}
            start_ln = _parse_int(start.get("line", 1))
            if start_ln is None:
                malformed += 1
                continue
            ln = max(1, start_ln)
            raw_end = item.get("end")
            end: dict[str, Any] = raw_end if isinstance(raw_end, dict) else {}
            end_ln_raw = _parse_int(end.get("line", ln))
            end_ln = max(ln, end_ln_raw if end_ln_raw is not None else ln)
            rule_id = str(item.get("check_id", "opengrep-rule"))[:160]
            raw_extra = item.get("extra")
            extra: dict[str, Any] = raw_extra if isinstance(raw_extra, dict) else {}
            sev = sev_map.get(str(extra.get("severity", "WARNING")).upper(), "medium")
            findings.append(
                ReviewFinding(
                    finding_id=_stable_id(self.tool_name, rule_id, fpath, ln),
                    category="security",
                    title=f"Static security rule match: {rule_id.split('.')[-1][:90]}",
                    description=redact_secrets(str(extra.get("message", rule_id)))[:500],
                    file_path=fpath,
                    line_start=ln,
                    line_end=end_ln,
                    evidence_snippet=redact_secrets(str(extra.get("lines", "")))[:200] or rule_id,
                    why_it_matters="Deterministic SAST rule matched a potentially vulnerable code pattern.",
                    severity=sev,
                    confidence_label="high",
                    confidence_basis="deterministic_rule",
                    suggested_remediation=redact_secrets(str(extra.get("fix", "Review rule guidance and remediate."))),
                    provenance=ProvenanceLabel.CONFIRMED_SCANNER_FINDING,
                    verification_state=VerificationState.SCANNER_VERIFIED,
                    source_tools=[self.tool_name],
                    rule_id=rule_id,
                )
            )
        if malformed:
            return ScannerRunResult(
                self.tool_name,
                info.version,
                "DEGRADED",
                duration,
                self.rules_path,
                findings,
                f"skipped {malformed} malformed finding entry(ies)",
            )
        return ScannerRunResult(self.tool_name, info.version, "SCANNED", duration, self.rules_path, findings)


# Minimal deterministic diff-level rule set (always available offline, zero external binaries).
# Honestly labeled `builtin-static`; does NOT replace Gitleaks, OSV-Scanner, or Opengrep!
_BUILTIN_RULES: tuple[tuple[str, FindingCategory, str, Severity, str, re.Pattern[str], str], ...] = (
    (
        "BUILTIN-SEC-001",
        "secret",
        "Hardcoded AWS-style access key pattern",
        "critical",
        "CWE-798",
        re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"),
        "Remove the key from source, rotate it if real, and load via env/secret manager.",
    ),
    (
        "BUILTIN-SEC-002",
        "secret",
        "Hardcoded GitHub/GitLab/API token pattern",
        "critical",
        "CWE-798",
        re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{22,}|glpat-[A-Za-z0-9_\-]{16,}|sk-[A-Za-z0-9_\-]{20,})\b"),
        "Revoke/rotate token if real and move it outside source control.",
    ),
    (
        "BUILTIN-SEC-003",
        "secret",
        "Embedded private key header",
        "critical",
        "CWE-321",
        re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----"),
        "Do not commit private keys; mount them via runtime secrets.",
    ),
    (
        "BUILTIN-SAST-001",
        "security",
        "Unsafe SQL string interpolation detected",
        "high",
        "CWE-89",
        re.compile(r"(?i)(?:execute|query)\s*\(\s*(?:f[\"'].*(?:SELECT|INSERT|UPDATE|DELETE)|[\"'].*(?:SELECT|INSERT|UPDATE|DELETE).*%\s*\()"),
        "Use parameterized placeholders instead of interpolating input into SQL.",
    ),
    (
        "BUILTIN-SAST-002",
        "security",
        "Subprocess invoked with shell=True",
        "high",
        "CWE-78",
        re.compile(r"subprocess\.(?:run|Popen|call)\([^)]*shell\s*=\s*True"),
        "Use an argv list with shell=False to prevent command injection.",
    ),
    (
        "BUILTIN-SAST-003",
        "security",
        "Insecure YAML deserialization (yaml.load without SafeLoader)",
        "high",
        "CWE-502",
        re.compile(r"yaml\.load\s*\((?![^)]*SafeLoader)"),
        "Use yaml.safe_load() or Loader=yaml.SafeLoader.",
    ),
)


def run_builtin_diff_scanner(diffs: list[FileDiff]) -> ScannerRunResult:
    """Run minimal deterministic regex checks directly on added diff lines (always offline)."""
    t0 = time.monotonic()
    findings: list[ReviewFinding] = []
    for fdiff in diffs:
        for hunk in fdiff.hunks:
            for ln in hunk.lines:
                if ln.kind != "add" or ln.new_line is None:
                    continue
                for rule_id, cat, title, sev, cwe, pattern, fix in _BUILTIN_RULES:
                    if pattern.search(ln.content):
                        findings.append(
                            ReviewFinding(
                                finding_id=_stable_id("builtin-static", rule_id, fdiff.file_path, ln.new_line),
                                category=cat,
                                title=title,
                                description=f"Deterministic builtin rule {rule_id} matched added line in {fdiff.file_path}.",
                                file_path=fdiff.file_path,
                                line_start=ln.new_line,
                                line_end=ln.new_line,
                                scope="changed_line",
                                evidence_snippet=redact_secrets(ln.content.strip())[:200],
                                why_it_matters="Matched a high-risk secret or insecure coding pattern.",
                                severity=sev,
                                confidence_label="high",
                                confidence_basis="deterministic_rule",
                                suggested_remediation=fix,
                                provenance=ProvenanceLabel.CONFIRMED_SCANNER_FINDING,
                                verification_state=VerificationState.SCANNER_VERIFIED,
                                source_tools=["builtin-static"],
                                rule_id=rule_id,
                                cwe_id=cwe,
                            )
                        )
    return ScannerRunResult(
        tool_name="builtin-static",
        tool_version="1.0.0",
        status="SCANNED",
        duration_ms=max(1, int((time.monotonic() - t0) * 1000)),
        ruleset_ref="builtin-minimal-v1",
        findings=findings,
    )
