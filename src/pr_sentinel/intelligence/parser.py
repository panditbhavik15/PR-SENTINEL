"""Tree-sitter CST parsing and enclosing symbol extraction with safe fallback."""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any

from pr_sentinel.core.models import FileDiff, ParseMode, SymbolInfo, SymbolKind

_TsLanguage: Any = None
_TsParser: Any = None
try:
    import tree_sitter_javascript as _ts_js
    import tree_sitter_python as _ts_py
    import tree_sitter_typescript as _ts_ts
    from tree_sitter import Language as _TsLanguage
    from tree_sitter import Parser as _TsParser

    _TS_AVAILABLE = True
except ImportError:  # pragma: no cover - optional AST extra
    _TS_AVAILABLE = False

_SYMBOL_NODE_TYPES: dict[str, dict[str, SymbolKind]] = {
    "python": {
        "function_definition": "function",
        "class_definition": "class",
        "import_statement": "import",
        "import_from_statement": "import",
    },
    "javascript": {
        "function_declaration": "function",
        "method_definition": "method",
        "class_declaration": "class",
        "import_statement": "import",
        "export_statement": "export",
    },
    "typescript": {
        "function_declaration": "function",
        "method_definition": "method",
        "class_declaration": "class",
        "interface_declaration": "interface",
        "import_statement": "import",
        "export_statement": "export",
    },
    "tsx": {
        "function_declaration": "function",
        "method_definition": "method",
        "class_declaration": "class",
        "interface_declaration": "interface",
        "import_statement": "import",
        "export_statement": "export",
    },
}


def _load_language(lang: str) -> Any | None:
    if not _TS_AVAILABLE:
        return None
    if lang == "python":
        return _TsLanguage(_ts_py.language())
    if lang == "javascript":
        return _TsLanguage(_ts_js.language())
    if lang == "typescript":
        return _TsLanguage(_ts_ts.language_typescript())
    if lang == "tsx":
        return _TsLanguage(_ts_ts.language_tsx())
    return None


@dataclass
class ParsedFileResult:
    file_path: str
    language: str
    parse_mode: ParseMode
    symbols: list[SymbolInfo] = field(default_factory=list)
    imports: list[str] = field(default_factory=list)
    has_syntax_errors: bool = False
    warning: str = ""


def _extract_symbol_name(node: Any, source_bytes: bytes) -> str:
    name_node = node.child_by_field_name("name")
    if name_node is not None:
        return source_bytes[name_node.start_byte : name_node.end_byte].decode("utf-8", errors="replace")
    text = source_bytes[node.start_byte : min(node.end_byte, node.start_byte + 80)].decode(
        "utf-8", errors="replace"
    )
    return text.splitlines()[0].strip()[:80]


def _extract_signature(node: Any, source_bytes: bytes) -> str:
    snippet = source_bytes[node.start_byte : min(node.end_byte, node.start_byte + 200)].decode(
        "utf-8", errors="replace"
    )
    first_line = snippet.splitlines()[0].strip() if snippet else ""
    return first_line[:180]


def _extract_import_target(lang: str, node: Any, source_bytes: bytes) -> str:
    text = source_bytes[node.start_byte : node.end_byte].decode("utf-8", errors="replace").strip()
    if lang == "python":
        parts = text.replace(",", " ").split()
        if parts and parts[0] == "from" and len(parts) >= 2:
            return parts[1]
        if parts and parts[0] == "import" and len(parts) >= 2:
            return parts[1]
    else:
        for quote in ('"', "'"):
            idx = text.find(quote)
            if idx != -1:
                end = text.find(quote, idx + 1)
                if end != -1:
                    return text[idx + 1 : end]
    return ""


def _reconstruct_source_from_hunks(file_diff: FileDiff) -> str:
    """Rebuild a new-file view indexed by real new line numbers (gaps stay blank).

    Concatenating hunk lines directly shifts symbol line numbers for multi-hunk diffs and
    skips removed lines. Placing each added/context line at its actual `new_line` keeps
    Tree-sitter coordinates aligned with the real file for evidence and batching.
    """
    max_line = 0
    for hunk in file_diff.hunks:
        for ln in hunk.lines:
            if ln.kind in ("add", "context") and ln.new_line is not None:
                max_line = max(max_line, ln.new_line)
    if max_line <= 0:
        return ""
    lines = [""] * max_line
    for hunk in file_diff.hunks:
        for ln in hunk.lines:
            if ln.kind in ("add", "context") and ln.new_line is not None and 1 <= ln.new_line <= max_line:
                lines[ln.new_line - 1] = ln.content
    return "\n".join(lines)


def parse_file_intelligence(
    file_diff: FileDiff,
    *,
    ast_max_bytes: int = 1_048_576,
    parse_timeout_s: float = 2.0,
) -> ParsedFileResult:
    """Parse supported languages using Tree-sitter CST; fall back safely otherwise."""
    source_text = file_diff.full_content
    if source_text is None:
        source_text = _reconstruct_source_from_hunks(file_diff)

    source_bytes = source_text.encode("utf-8", errors="replace")
    if len(source_bytes) > ast_max_bytes:
        return ParsedFileResult(
            file_path=file_diff.file_path,
            language=file_diff.language,
            parse_mode="text_fallback",
            warning=f"source size {len(source_bytes)} exceeds ast_max_bytes ({ast_max_bytes}); used text_fallback",
        )

    ts_lang = _load_language(file_diff.language)
    if ts_lang is None or not source_bytes.strip():
        return ParsedFileResult(
            file_path=file_diff.file_path,
            language=file_diff.language,
            parse_mode="text_fallback",
            warning="" if source_bytes.strip() else "empty source content",
        )

    start_t = time.monotonic()
    parser = _TsParser(ts_lang)
    tree = parser.parse(source_bytes)
    elapsed = time.monotonic() - start_t
    if elapsed > parse_timeout_s:
        return ParsedFileResult(
            file_path=file_diff.file_path,
            language=file_diff.language,
            parse_mode="text_fallback",
            warning=f"parse time {elapsed:.2f}s exceeded parse_timeout_s ({parse_timeout_s}s)",
        )

    node_kind_map = _SYMBOL_NODE_TYPES.get(file_diff.language, {})
    changed_lines = file_diff.changed_new_lines()
    symbols: list[SymbolInfo] = []
    imports: list[str] = []
    has_errors = bool(tree.root_node.has_error)

    # Iterative DFS (avoids RecursionError on deeply nested hostile files).
    stack: list[Any] = [tree.root_node]
    visited = 0
    max_nodes = 25_000
    while stack:
        if time.monotonic() - start_t > parse_timeout_s:
            return ParsedFileResult(
                file_path=file_diff.file_path,
                language=file_diff.language,
                parse_mode="text_fallback",
                symbols=symbols,
                imports=imports,
                has_syntax_errors=has_errors,
                warning="AST walk exceeded parse_timeout_s; partial symbols preserved",
            )
        node = stack.pop()
        visited += 1
        if visited > max_nodes:
            break
        mapped = node_kind_map.get(node.type)
        if mapped:
            ln_start = int(node.start_point.row) + 1
            ln_end = int(node.end_point.row) + 1
            touched = any(ln_start <= ln <= ln_end for ln in changed_lines)
            if mapped == "import":
                target = _extract_import_target(file_diff.language, node, source_bytes)
                if target:
                    imports.append(target)
                symbols.append(
                    SymbolInfo(
                        name=target or _extract_symbol_name(node, source_bytes),
                        kind="import",
                        line_start=ln_start,
                        line_end=ln_end,
                        signature=_extract_signature(node, source_bytes),
                        changed=touched,
                    )
                )
            else:
                excerpt = ""
                if touched and (ln_end - ln_start) <= 120:
                    excerpt = source_bytes[node.start_byte : min(node.end_byte, node.start_byte + 4_000)].decode(
                        "utf-8", errors="replace"
                    )
                sym_kind: SymbolKind = mapped
                if mapped == "function" and node.parent is not None and node.parent.type in ("block", "class_body"):
                    sym_kind = "method"
                symbols.append(
                    SymbolInfo(
                        name=_extract_symbol_name(node, source_bytes),
                        kind=sym_kind,
                        line_start=ln_start,
                        line_end=ln_end,
                        signature=_extract_signature(node, source_bytes),
                        body_excerpt=excerpt,
                        changed=touched,
                    )
                )
        for child in reversed(node.children):
            stack.append(child)

    symbols.sort(key=lambda s: (s.line_start, s.line_end))
    return ParsedFileResult(
        file_path=file_diff.file_path,
        language=file_diff.language,
        parse_mode="tree_sitter",
        symbols=symbols,
        imports=sorted(set(imports)),
        has_syntax_errors=has_errors,
    )
