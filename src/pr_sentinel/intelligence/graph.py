"""Lightweight import, test-pair, and symbol dependency graph (no untrusted execution)."""

from __future__ import annotations

import posixpath
from dataclasses import dataclass, field
from typing import Literal

from pr_sentinel.core.models import DependencyEdge, InterfaceContractDigest, SymbolInfo
from pr_sentinel.intelligence.parser import ParsedFileResult

EdgeKind = Literal["import", "call", "test_pair", "config_ref", "shared_symbol"]


@dataclass
class DependencyGraph:
    """Directed adjacency graph linking changed files and interfaces."""

    edges: list[DependencyEdge] = field(default_factory=list)
    parsed: dict[str, ParsedFileResult] = field(default_factory=dict)

    def neighbors(self, file_path: str) -> set[str]:
        out: set[str] = set()
        for edge in self.edges:
            if edge.source_file == file_path:
                out.add(edge.target_file)
            elif edge.target_file == file_path:
                out.add(edge.source_file)
        return out

    def callers_of(self, file_path: str) -> list[str]:
        return sorted({e.source_file for e in self.edges if e.target_file == file_path})


def _stem_key(path: str) -> str:
    base = posixpath.basename(path)
    stem, _ = posixpath.splitext(base)
    if stem.startswith("test_"):
        stem = stem[5:]
    if stem.endswith(("_test", ".test", ".spec")):
        for suffix in ("_test", ".test", ".spec"):
            if stem.endswith(suffix):
                stem = stem[: -len(suffix)]
                break
    return stem.lower()


def _resolve_import_to_file(source_file: str, imp: str, all_paths: set[str]) -> str | None:
    if not imp:
        return None
    src_dir = posixpath.dirname(source_file)
    # Relative JS/TS import: ./foo, ../bar/baz
    if imp.startswith(".") and not imp.startswith("..") and "/" in imp or imp.startswith("../"):
        joined = posixpath.normpath(posixpath.join(src_dir, imp))
        candidates = [
            joined,
            *(f"{joined}{ext}" for ext in (".ts", ".tsx", ".js", ".jsx", ".mjs", ".py")),
            *(f"{joined}/index{ext}" for ext in (".ts", ".tsx", ".js", ".jsx")),
            f"{joined}/__init__.py",
        ]
        for cand in candidates:
            if cand in all_paths and cand != source_file:
                return cand

    # Python dotted module import: pkg.mod or .mod
    cleaned = imp.lstrip(".")
    mod_path = cleaned.replace(".", "/")
    if mod_path:
        for cand in (
            f"{mod_path}.py",
            f"src/{mod_path}.py",
            f"{mod_path}/__init__.py",
            f"src/{mod_path}/__init__.py",
            posixpath.normpath(posixpath.join(src_dir, f"{mod_path}.py")),
        ):
            if cand in all_paths and cand != source_file:
                return cand
        # Suffix match fallback (e.g., `from auth import verify` matching `app/auth.py`).
        for path in sorted(all_paths):
            if path != source_file and (path.endswith(f"/{mod_path}.py") or path == f"{mod_path}.py"):
                return path
    return None


def build_dependency_graph(parsed_files: dict[str, ParsedFileResult]) -> DependencyGraph:
    """Build import, shared-symbol, and test-pair edges across changed files."""
    all_paths = set(parsed_files)
    edges: list[DependencyEdge] = []
    seen: set[tuple[str, str, str, str]] = set()

    def _add(src: str, dst: str, kind: EdgeKind, sym: str = "") -> None:
        if src == dst:
            return
        key = (src, dst, kind, sym)
        if key not in seen:
            seen.add(key)
            edges.append(DependencyEdge(source_file=src, target_file=dst, kind=kind, symbol=sym))

    # 1. Import resolution edges
    for path, parsed in sorted(parsed_files.items()):
        for imp in parsed.imports:
            target = _resolve_import_to_file(path, imp, all_paths)
            if target:
                _add(path, target, "import", imp)

    # 2. Test-pair edges (e.g., foo.py <-> test_foo.py)
    by_stem: dict[str, list[str]] = {}
    for path in sorted(all_paths):
        by_stem.setdefault(_stem_key(path), []).append(path)
    for stem, group in by_stem.items():
        if len(group) >= 2 and stem:
            for i in range(len(group)):
                for j in range(i + 1, len(group)):
                    a, b = group[i], group[j]
                    if ("test" in a.lower()) != ("test" in b.lower()):
                        _add(a, b, "test_pair", stem)

    # 3. Changed-symbol reference heuristic (lightweight cross-file link)
    exported: dict[str, list[tuple[str, SymbolInfo]]] = {}
    for path, parsed in sorted(parsed_files.items()):
        for sym in parsed.symbols:
            if sym.kind in ("function", "method", "class", "interface", "export") and sym.changed:
                if len(sym.name) >= 4 and sym.name not in ("main", "init", "test", "self", "data"):
                    exported.setdefault(sym.name, []).append((path, sym))

    for sym_name, defs in exported.items():
        for def_path, _ in defs:
            for other_path, other_parsed in sorted(parsed_files.items()):
                if other_path == def_path:
                    continue
                for other_sym in other_parsed.symbols:
                    if other_sym.body_excerpt and sym_name in other_sym.body_excerpt:
                        _add(other_path, def_path, "shared_symbol", sym_name)
                        break

    return DependencyGraph(edges=edges, parsed=parsed_files)


def build_contract_digests(graph: DependencyGraph) -> list[InterfaceContractDigest]:
    """Produce compact interface-contract digests for files with changed symbols/callers."""
    digests: list[InterfaceContractDigest] = []
    for path, parsed in sorted(graph.parsed.items()):
        changed_syms = [
            s
            for s in parsed.symbols
            if s.changed and s.kind in ("function", "method", "class", "interface", "export")
        ]
        callers = graph.callers_of(path)
        if not changed_syms and not callers:
            continue
        summary_parts = [f"{s.kind} {s.name}: {s.signature}" for s in changed_syms[:12]]
        digests.append(
            InterfaceContractDigest(
                file_path=path,
                symbols=changed_syms[:12],
                related_callers=callers[:12],
                summary="; ".join(summary_parts)[:1_000],
            )
        )
    return digests
