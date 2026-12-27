"""Canonical JSON exporter and JSON Schema validation helpers."""

from __future__ import annotations

import json
from pathlib import Path

from jsonschema import Draft202012Validator

from pr_sentinel.core.models import ReviewResult


def export_json(result: ReviewResult, *, indent: int = 2) -> str:
    """Serialize a ReviewResult to canonical, secret-redacted JSON."""
    return json.dumps(result.model_dump(mode="json"), indent=indent, ensure_ascii=False) + "\n"


def validate_result_schema(result: ReviewResult, schema_path: Path) -> list[str]:
    """Validate serialized ReviewResult against a JSON Schema file on disk."""
    schema = json.loads(schema_path.read_text(encoding="utf-8"))
    validator = Draft202012Validator(schema)
    payload = result.model_dump(mode="json")
    return [f"{list(err.path)}: {err.message}" for err in validator.iter_errors(payload)]
