"""Strict unified diff parser, path-traversal sanitizer, and normalizer."""

from __future__ import annotations

import hashlib
import posixpath
import re

from pr_sentinel.core.models import (
    ChangeRequest,
    ChangeType,
    DiffHunk,
    DiffLine,
    FileDiff,
    IngestionMode,
    NormalizedDiff,
)
from pr_sentinel.errors import DiffParseError, SecurityPolicyError

_DIFF_GIT_RE = re.compile(r"^diff --git a/(.*) b/(.*)$")
_HUNK_RE = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@(?: (.*))?$")

_EXTENSION_LANG: dict[str, str] = {
    ".py": "python",
    ".pyi": "python",
    ".js": "javascript",
    ".mjs": "javascript",
    ".cjs": "javascript",
    ".jsx": "javascript",
    ".ts": "typescript",
    ".mts": "typescript",
    ".cts": "typescript",
    ".tsx": "tsx",
    ".go": "go",
    ".rs": "rust",
    ".java": "java",
    ".kt": "kotlin",
    ".cs": "csharp",
    ".c": "c",
    ".h": "c",
    ".cpp": "cpp",
    ".hpp": "cpp",
    ".rb": "ruby",
    ".php": "php",
    ".sh": "shell",
    ".bash": "shell",
    ".yml": "yaml",
    ".yaml": "yaml",
    ".json": "json",
    ".toml": "toml",
    ".sql": "sql",
    ".md": "markdown",
    ".html": "html",
    ".css": "css",
    ".dockerfile": "dockerfile",
}


def detect_language(path: str) -> str:
    """Detect programming/markup language deterministically from file path."""
    base = posixpath.basename(path).lower()
    if base == "dockerfile" or base.startswith("dockerfile."):
        return "dockerfile"
    if base == "makefile":
        return "makefile"
    _, ext = posixpath.splitext(base)
    return _EXTENSION_LANG.get(ext, "unknown")


def sanitize_repo_path(raw_path: str) -> str:
    """Normalize a diff path to safe POSIX-relative form, rejecting traversal/control chars."""
    if "\x00" in raw_path or "\n" in raw_path or "\r" in raw_path:
        raise SecurityPolicyError(f"illegal control character in path: {raw_path!r}")
    path = raw_path.strip().strip('"').replace("\\", "/")
    if path in ("/dev/null", "dev/null", ""):
        return ""
    if path.startswith(("a/", "b/")):
        path = path[2:]
    if path.startswith("/") or re.match(r"^[A-Za-z]:/", path):
        raise SecurityPolicyError(f"absolute path rejected in diff: {raw_path!r}")
    normalized = posixpath.normpath(path)
    if normalized in ("..", ".") or normalized.startswith("../") or "/../" in normalized:
        raise SecurityPolicyError(f"path traversal rejected in diff: {raw_path!r}")
    return normalized


def parse_unified_diff(
    raw_diff: str, change: ChangeRequest, *, ingestion_mode: IngestionMode = "local_git"
) -> NormalizedDiff:
    """Parse standard unified diff text into a canonical `NormalizedDiff`.

    Rejects path traversal (`../`), absolute paths, and malformed NUL payloads.
    Preserves binary, renamed, copied, added, and deleted entries explicitly.
    """
    if "\x00" in raw_diff:
        raise DiffParseError("diff payload contains NUL byte")

    normalized_text = raw_diff.replace("\r\n", "\n").replace("\r", "\n")
    digest = hashlib.sha256(normalized_text.encode("utf-8", errors="replace")).hexdigest()
    warnings: list[str] = []
    if not normalized_text.strip():
        return NormalizedDiff(
            change=change,
            files=[],
            diff_sha256=digest,
            ingestion_mode=ingestion_mode,
            warnings=[],
        )

    lines = normalized_text.split("\n")
    files: list[FileDiff] = []
    idx = 0

    while idx < len(lines):
        line = lines[idx]
        m = _DIFF_GIT_RE.match(line)
        if not m:
            idx += 1
            continue

        raw_a, raw_b = m.group(1), m.group(2)
        idx += 1
        old_path_hint = sanitize_repo_path(raw_a)
        new_path_hint = sanitize_repo_path(raw_b)
        change_type: ChangeType = "modified"
        is_binary = False
        rename_from: str | None = None
        rename_to: str | None = None
        hunks: list[DiffHunk] = []
        raw_section: list[str] = [line]
        old_hdr = old_path_hint
        new_hdr = new_path_hint
        lines_added = 0
        lines_deleted = 0

        while idx < len(lines) and not _DIFF_GIT_RE.match(lines[idx]):
            cur = lines[idx]
            raw_section.append(cur)

            if cur.startswith("new file mode"):
                change_type = "added"
                idx += 1
                continue
            if cur.startswith("deleted file mode"):
                change_type = "deleted"
                idx += 1
                continue
            if cur.startswith("rename from "):
                rename_from = sanitize_repo_path(cur[len("rename from ") :])
                change_type = "renamed"
                idx += 1
                continue
            if cur.startswith("rename to "):
                rename_to = sanitize_repo_path(cur[len("rename to ") :])
                change_type = "renamed"
                idx += 1
                continue
            if cur.startswith("copy from "):
                rename_from = sanitize_repo_path(cur[len("copy from ") :])
                change_type = "copied"
                idx += 1
                continue
            if cur.startswith("copy to "):
                rename_to = sanitize_repo_path(cur[len("copy to ") :])
                change_type = "copied"
                idx += 1
                continue
            if cur.startswith("Binary files ") or cur == "GIT binary patch":
                is_binary = True
                change_type = "binary"
                idx += 1
                continue
            if cur.startswith("--- "):
                target = cur[4:].strip()
                old_hdr = "" if target == "/dev/null" else sanitize_repo_path(target)
                if not old_hdr:
                    change_type = "added"
                idx += 1
                continue
            if cur.startswith("+++ "):
                target = cur[4:].strip()
                new_hdr = "" if target == "/dev/null" else sanitize_repo_path(target)
                if not new_hdr:
                    change_type = "deleted"
                idx += 1
                continue

            hm = _HUNK_RE.match(cur)
            if hm:
                old_start = int(hm.group(1))
                old_count = int(hm.group(2)) if hm.group(2) is not None else 1
                new_start = int(hm.group(3))
                new_count = int(hm.group(4)) if hm.group(4) is not None else 1
                old_ln = old_start
                new_ln = new_start
                hunk_lines: list[DiffLine] = []
                idx += 1
                while idx < len(lines):
                    hl = lines[idx]
                    if _DIFF_GIT_RE.match(hl) or _HUNK_RE.match(hl):
                        break
                    if hl.startswith("\\ No newline at end of file"):
                        raw_section.append(hl)
                        idx += 1
                        continue
                    if not hl and idx == len(lines) - 1:
                        idx += 1
                        break
                    if hl.startswith("+"):
                        hunk_lines.append(DiffLine(kind="add", content=hl[1:], new_line=new_ln))
                        new_ln += 1
                        lines_added += 1
                    elif hl.startswith("-"):
                        hunk_lines.append(DiffLine(kind="delete", content=hl[1:], old_line=old_ln))
                        old_ln += 1
                        lines_deleted += 1
                    elif hl.startswith(" "):
                        hunk_lines.append(
                            DiffLine(kind="context", content=hl[1:], old_line=old_ln, new_line=new_ln)
                        )
                        old_ln += 1
                        new_ln += 1
                    else:
                        warnings.append(f"unexpected diff line skipped inside hunk for {new_hdr or old_hdr!r}")
                    raw_section.append(hl)
                    idx += 1
                hunks.append(
                    DiffHunk(
                        header=cur,
                        old_start=old_start,
                        old_count=old_count,
                        new_start=new_start,
                        new_count=new_count,
                        lines=hunk_lines,
                    )
                )
                continue

            idx += 1

        effective_path = rename_to or new_hdr or old_hdr or new_path_hint or old_path_hint
        if not effective_path:
            raise DiffParseError("diff entry missing both old and new file paths")
        old_effective = rename_from or (old_hdr if old_hdr and old_hdr != effective_path else None)
        patch_text = "\n".join(raw_section)
        files.append(
            FileDiff(
                file_path=effective_path,
                old_path=old_effective,
                change_type=change_type,
                is_binary=is_binary,
                lines_added=lines_added,
                lines_deleted=lines_deleted,
                byte_size=len(patch_text.encode("utf-8", errors="replace")),
                hunks=hunks,
                language=detect_language(effective_path),
                raw_patch=patch_text,
            )
        )

    if not files and normalized_text.strip():
        raise DiffParseError("non-empty diff did not contain any valid 'diff --git' headers")

    return NormalizedDiff(
        change=change,
        files=files,
        diff_sha256=digest,
        ingestion_mode=ingestion_mode,
        warnings=warnings,
    )
