"""Safe unified-diff generation, hashing, language detection, and atomic workspace writes."""

from __future__ import annotations

import difflib
import hashlib
import os
import tempfile
from pathlib import Path

from pr_sentinel.autofix.models import SideBySideFileDiff
from pr_sentinel.errors import AutoFixError

_EXT_LANG: dict[str, str] = {
    ".py": "python",
    ".js": "javascript",
    ".mjs": "javascript",
    ".cjs": "javascript",
    ".jsx": "javascript",
    ".ts": "typescript",
    ".tsx": "typescript",
    ".yaml": "yaml",
    ".yml": "yaml",
    ".json": "json",
    ".go": "go",
    ".rs": "rust",
    ".java": "java",
    ".sh": "shell",
    ".sql": "sql",
    ".toml": "toml",
}


def detect_language(file_path: str) -> str:
    ext = Path(file_path).suffix.lower()
    return _EXT_LANG.get(ext, "unknown")


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def build_unified_diff(file_path: str, original: str, updated: str) -> tuple[str, int, int]:
    """Generate a deterministic unified diff and `(added, deleted)` line counts."""
    orig_lines = original.splitlines(keepends=True)
    upd_lines = updated.splitlines(keepends=True)
    norm_path = file_path.replace("\\", "/")
    while norm_path.startswith("./"):
        norm_path = norm_path[2:]
    norm_path = norm_path.lstrip("/")
    diff_lines = list(
        difflib.unified_diff(
            orig_lines,
            upd_lines,
            fromfile=f"a/{norm_path}",
            tofile=f"b/{norm_path}",
            lineterm="\n",
        )
    )
    added = sum(1 for ln in diff_lines if ln.startswith("+") and not ln.startswith("+++"))
    deleted = sum(1 for ln in diff_lines if ln.startswith("-") and not ln.startswith("---"))
    text = "".join(ln if ln.endswith("\n") else f"{ln}\n" for ln in diff_lines)
    return text, added, deleted


def make_side_by_side(file_path: str, original: str, updated: str) -> SideBySideFileDiff:
    unified, added, deleted = build_unified_diff(file_path, original, updated)
    norm_path = file_path.replace("\\", "/")
    while norm_path.startswith("./"):
        norm_path = norm_path[2:]
    norm_path = norm_path.lstrip("/")
    return SideBySideFileDiff(
        file_path=norm_path,
        language=detect_language(file_path),
        original_code=original,
        updated_code=updated,
        unified_diff=unified,
        lines_added=added,
        lines_deleted=deleted,
    )


def validate_patch_non_empty(original: str, updated: str, unified_diff: str) -> None:
    if "\x00" in updated:
        raise AutoFixError("generated patch contains NUL byte")
    if original == updated or not unified_diff.strip():
        raise AutoFixError("generated patch produced no changes relative to the original file")


def atomic_write_text(target: Path, content: str) -> None:
    """Atomically replace ``target`` via a sibling temp file to prevent partial writes."""
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(dir=target.parent, prefix=target.name + ".", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as fh:
            fh.write(content)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_name, target)
    except BaseException:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise
