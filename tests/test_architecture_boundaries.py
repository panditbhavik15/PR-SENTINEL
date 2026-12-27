"""Enforce hexagonal boundary: `pr_sentinel.core` must stay free of Git/LLM/web SDK imports."""

from __future__ import annotations

import ast
from pathlib import Path

FORBIDDEN_IMPORT_PREFIXES = (
    "fastapi",
    "uvicorn",
    "httpx",
    "requests",
    "github",
    "gitlab",
    "atlassian",
    "openai",
    "anthropic",
    "ollama",
    "sqlite3",
    "pr_sentinel.providers.git",
    "pr_sentinel.providers.llm.ollama",
    "pr_sentinel.providers.llm.openai_compat",
    "pr_sentinel.providers.llm.mock",
    "pr_sentinel.server",
)


def test_core_modules_have_no_forbidden_imports() -> None:
    core_dir = Path(__file__).resolve().parents[1] / "src" / "pr_sentinel" / "core"
    violations: list[str] = []
    for py_file in sorted(core_dir.glob("*.py")):
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name.startswith(FORBIDDEN_IMPORT_PREFIXES):
                        violations.append(f"{py_file.name}:{node.lineno} imports {alias.name}")
            elif isinstance(node, ast.ImportFrom) and node.module:
                if node.module.startswith(FORBIDDEN_IMPORT_PREFIXES):
                    violations.append(f"{py_file.name}:{node.lineno} imports from {node.module}")
    assert violations == [], "Core boundary violated:\n" + "\n".join(violations)
