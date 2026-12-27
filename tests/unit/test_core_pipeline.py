"""Unit tests for config, diff normalization, classification, ledger, AST, batching, evidence, dedup, ranker, and exporters."""

from __future__ import annotations

import json
import logging
from pathlib import Path

import pytest

from pr_sentinel.config import load_config
from pr_sentinel.core.batcher import build_review_batches
from pr_sentinel.core.classifier import classify_file
from pr_sentinel.core.dedup import deduplicate_findings
from pr_sentinel.core.diff_normalizer import parse_unified_diff
from pr_sentinel.core.engine import ReviewEngine
from pr_sentinel.core.evidence import validate_findings_evidence
from pr_sentinel.core.grouping import group_related_files
from pr_sentinel.core.ledger import FileStatusLedger
from pr_sentinel.core.models import (
    ChangeRequest,
    FileClassification,
    FileDiff,
    FileStatus,
    FileStatusEntry,
    ProvenanceLabel,
    RepositoryRef,
    ReviewFinding,
    VerificationState,
)
from pr_sentinel.core.ranker import rank_and_filter_findings
from pr_sentinel.errors import ConfigError, DiffParseError
from pr_sentinel.exporters.json_export import validate_result_schema
from pr_sentinel.exporters.sarif import export_gitlab_code_climate, export_sarif
from pr_sentinel.intelligence.graph import build_contract_digests, build_dependency_graph
from pr_sentinel.intelligence.parser import parse_file_intelligence
from pr_sentinel.logging_utils import JsonRedactingFormatter
from pr_sentinel.providers.llm.mock import MockModelProvider
from pr_sentinel.storage.sqlite_store import SQLiteCheckpointStore


def _change() -> ChangeRequest:
    return ChangeRequest(
        provider="local",
        repo=RepositoryRef(provider="local", repo_id="r", display_name="org/repo"),
        base_sha="a" * 40,
        head_sha="b" * 40,
    )


def test_config_validation_and_safe_summary() -> None:
    cfg = load_config(env={"PR_SENTINEL_MODEL_PROVIDER": "mock", "PR_SENTINEL_GITHUB_TOKEN": "fake-secret-value-123456"})
    summary = cfg.safe_summary()
    assert summary["github_token_set"] is True
    assert "fake-secret-value-123456" not in json.dumps(summary)
    with pytest.raises(ConfigError):
        load_config(env={"PR_SENTINEL_OFFLINE": "maybe"})
    with pytest.raises(ConfigError):
        load_config(env={"PR_SENTINEL_SERVER_PORT": "99999"})


def test_json_logger_redacts_secrets() -> None:
    fake_tok = "ghp_" + "A" * 24
    formatter = JsonRedactingFormatter()
    rec = logging.LogRecord("pr_sentinel", logging.INFO, "", 1, f"leaked {fake_tok}", (), None)
    rendered = formatter.format(rec)
    assert fake_tok not in rendered
    assert "[REDACTED:github_token]" in rendered


def test_diff_normalizer_empty_rename_delete_binary_and_malformed() -> None:
    empty = parse_unified_diff("", _change())
    assert empty.files == []

    diff_text = "\n".join(
        [
            "diff --git a/old.py b/new.py",
            "similarity index 90%",
            "rename from old.py",
            "rename to new.py",
            "--- a/old.py",
            "+++ b/new.py",
            "@@ -1,2 +1,2 @@",
            "-def old(): pass",
            "+def new(): pass",
            "diff --git a/removed.py b/removed.py",
            "deleted file mode 100644",
            "--- a/removed.py",
            "+++ /dev/null",
            "@@ -1,1 +0,0 @@",
            "-print('bye')",
            "diff --git a/logo.png b/logo.png",
            "Binary files /dev/null and b/logo.png differ",
        ]
    )
    parsed = parse_unified_diff(diff_text, _change())
    by_path = {f.file_path: f for f in parsed.files}
    assert by_path["new.py"].change_type == "renamed"
    assert by_path["new.py"].old_path == "old.py"
    assert by_path["removed.py"].change_type == "deleted"
    assert by_path["logo.png"].is_binary is True

    with pytest.raises(DiffParseError):
        parse_unified_diff("not a valid unified diff", _change())


def test_classifier_excludes_generated_lockfile_binary_sensitive() -> None:
    assert classify_file(FileDiff(file_path="package-lock.json")).classification == FileClassification.LOCKFILE
    assert classify_file(FileDiff(file_path="api/types.pb.go")).classification == FileClassification.GENERATED
    assert classify_file(FileDiff(file_path="img/a.png", is_binary=True)).classification == FileClassification.BINARY
    assert classify_file(FileDiff(file_path=".env.production")).classification == FileClassification.SENSITIVE
    assert classify_file(FileDiff(file_path="src/gen.py", full_content="# @generated\nx = 1")).classification == FileClassification.GENERATED
    assert classify_file(FileDiff(file_path="src/app.py")).llm_eligible is True


def test_ledger_requires_reasons_and_enforces_invariant() -> None:
    with pytest.raises(ValueError):
        FileStatusEntry(file_path="a.py", status=FileStatus.EXCLUDED)
    ledger = FileStatusLedger([FileStatusEntry(file_path="a.py", status=FileStatus.REVIEWED)])
    ledger.assert_invariant({"a.py"})
    with pytest.raises(AssertionError):
        ledger.assert_invariant({"a.py", "b.py"})


def test_tree_sitter_python_ts_syntax_error_and_fallback() -> None:
    py_diff = parse_unified_diff(
        "diff --git a/a.py b/a.py\n--- /dev/null\n+++ b/a.py\n@@ -0,0 +1,4 @@\n+import os\n+def greet(name):\n+    return name\n+",
        _change(),
    ).files[0]
    py_diff.full_content = "import os\ndef greet(name):\n    return name\n"
    res_py = parse_file_intelligence(py_diff)
    assert res_py.parse_mode == "tree_sitter"
    assert "os" in res_py.imports
    assert any(s.name == "greet" and s.changed for s in res_py.symbols)

    ts_diff = FileDiff(
        file_path="web/app.ts",
        language="typescript",
        full_content="export function broken(x: number { return x; }",
    )
    res_ts = parse_file_intelligence(ts_diff)
    assert res_ts.parse_mode == "tree_sitter"
    assert res_ts.has_syntax_errors is True

    hs_diff = FileDiff(file_path="src/Main.hs", language="unknown", full_content="main = putStrLn \"hi\"")
    res_hs = parse_file_intelligence(hs_diff)
    assert res_hs.parse_mode == "text_fallback"


def test_dependency_grouping_and_batching_with_overflow() -> None:
    a = parse_file_intelligence(FileDiff(file_path="app/auth.py", language="python", full_content="def verify_user(x):\n    return x\n"))
    b = parse_file_intelligence(FileDiff(file_path="app/routes.py", language="python", full_content="from app.auth import verify_user\ndef run(x):\n    return verify_user(x)\n"))
    graph = build_dependency_graph({"app/auth.py": a, "app/routes.py": b})
    assert any(e.source_file == "app/routes.py" and e.target_file == "app/auth.py" for e in graph.edges)
    groups = group_related_files(["app/auth.py", "app/routes.py"], graph.edges)
    assert len(groups) == 1
    assert set(groups[0].file_paths) == {"app/auth.py", "app/routes.py"}

    diffs = {
        "app/auth.py": FileDiff(file_path="app/auth.py", language="python", full_content="def verify_user(x):\n    return x\n"),
        "app/routes.py": FileDiff(file_path="app/routes.py", language="python", full_content="from app.auth import verify_user\n"),
    }
    batches, overflow = build_review_batches(
        groups, diffs, {"app/auth.py": a.symbols, "app/routes.py": b.symbols}, build_contract_digests(graph), batch_token_budget=6000
    )
    assert overflow == []
    assert len(batches) >= 1


def test_evidence_validation_dedup_fusion_and_ranking() -> None:
    fdiff = parse_unified_diff(
        "diff --git a/app.py b/app.py\n--- /dev/null\n+++ b/app.py\n@@ -0,0 +1,3 @@\n+x = 1\n+db.execute(f'SELECT {x}')\n+y = 2\n",
        _change(),
    ).files[0]
    diffs = {"app.py": fdiff}

    hallucinated = ReviewFinding(
        finding_id="h1",
        category="logic_error",
        title="Ghost bug",
        description="Does not exist in file.",
        file_path="ghost.py",
        line_start=1,
        line_end=1,
        evidence_snippet="ghost()",
        why_it_matters="test",
        severity="high",
        confidence_label="low",
        provenance=ProvenanceLabel.AI_SUGGESTED_FINDING,
        verification_state=VerificationState.VERIFIED,
        source_tools=["mock:v1"],
    )
    bad_line = hallucinated.model_copy(update={"finding_id": "h2", "file_path": "app.py", "line_start": 99, "line_end": 99})
    bad_snip = hallucinated.model_copy(update={"finding_id": "h3", "file_path": "app.py", "line_start": 2, "line_end": 2, "evidence_snippet": "totally_wrong_code()"})
    valid_ai = hallucinated.model_copy(
        update={
            "finding_id": "ai1",
            "category": "security",
            "title": "SQL string interpolation",
            "file_path": "app.py",
            "line_start": 2,
            "line_end": 2,
            "evidence_snippet": "db.execute(f'SELECT {x}')",
            "cwe_id": "CWE-89",
        }
    )
    scanner_hit = valid_ai.model_copy(
        update={
            "finding_id": "sc1",
            "provenance": ProvenanceLabel.CONFIRMED_SCANNER_FINDING,
            "verification_state": VerificationState.SCANNER_VERIFIED,
            "confidence_basis": "deterministic_rule",
            "source_tools": ["builtin-static"],
            "rule_id": "BUILTIN-SAST-001",
        }
    )
    verified, rejected = validate_findings_evidence([hallucinated, bad_line, bad_snip, valid_ai, scanner_hit], diffs)
    assert {r.reason for r in rejected} == {"missing_file", "line_out_of_bounds", "snippet_mismatch"}
    assert len(verified) == 2

    merged, dup_count = deduplicate_findings(verified)
    assert dup_count == 1
    assert len(merged) == 1
    assert merged[0].provenance == ProvenanceLabel.CONFIRMED_SCANNER_FINDING
    assert merged[0].confidence_basis == "hybrid_corroborated"
    assert merged[0].ai_enrichment is not None

    ranked, suppressed = rank_and_filter_findings(merged, suppressed_rules=["BUILTIN-SAST-001"])
    assert ranked == []
    assert suppressed[0].reason == "suppressed_rule"


def test_schema_validation_sarif_and_sqlite_purge(tmp_path: Path) -> None:
    diff = parse_unified_diff(
        "diff --git a/app.py b/app.py\n--- /dev/null\n+++ b/app.py\n@@ -0,0 +1,2 @@\n+if x == None:\n+    pass\n",
        _change(),
    )
    store = SQLiteCheckpointStore(tmp_path / "state.db")
    try:
        res = ReviewEngine(model_provider=MockModelProvider(), checkpoint_store=store).review(diff)
        schema_path = Path(__file__).resolve().parents[2] / "schemas" / "report.schema.json"
        assert validate_result_schema(res, schema_path) == []
        sarif = json.loads(export_sarif(res))
        assert sarif["version"] == "2.1.0"
        assert sarif["runs"][0]["results"]
        cc = json.loads(export_gitlab_code_climate(res))
        assert isinstance(cc, list) and cc
        assert store.get_result(res.run_id) is not None
        assert store.delete_run(res.run_id) is True
        assert store.get_result(res.run_id) is None
    finally:
        store.close()
