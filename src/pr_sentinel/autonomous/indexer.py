"""Persistent incremental repository intelligence, dependency graph, impact analysis, and hybrid search."""

from __future__ import annotations

import ast
import hashlib
import json
import math
import posixpath
import re
import subprocess
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

from pr_sentinel.autofix.patcher import detect_language
from pr_sentinel.autonomous.models import (
    ChangeImpactReport,
    IndexedFile,
    IndexedSymbol,
    RepoEndpoint,
    RepoIndexSnapshot,
    RepoSchemaModel,
    SearchHit,
)
from pr_sentinel.core.models import DependencyEdge
from pr_sentinel.errors import SecurityPolicyError
from pr_sentinel.storage.sqlite_store import SQLiteCheckpointStore

_IGNORED_DIRS = frozenset(
    {
        ".git",
        "node_modules",
        ".venv",
        "venv",
        "__pycache__",
        ".pytest_cache",
        ".mypy_cache",
        ".ruff_cache",
        "dist",
        "build",
        "htmlcov",
        ".pr-sentinel",
        "static",
    }
)
_MANIFEST_NAMES = frozenset(
    {
        "pyproject.toml",
        "requirements.txt",
        "requirements-dev.txt",
        "package.json",
        "package-lock.json",
        "poetry.lock",
        "Cargo.toml",
        "go.mod",
    }
)
_INDEX_EXTS = frozenset(
    {
        ".py",
        ".js",
        ".mjs",
        ".cjs",
        ".jsx",
        ".ts",
        ".tsx",
        ".go",
        ".rs",
        ".java",
        ".sql",
        ".yaml",
        ".yml",
        ".json",
        ".toml",
        ".md",
        ".sh",
    }
)
_JS_FUNC_RE = re.compile(
    r"(?m)^\s*(?:export\s+)?(?:async\s+)?(?:function\s+([A-Za-z_]\w*)\s*\(|class\s+([A-Za-z_]\w*))"
)
_JS_IMPORT_RE = re.compile(r"""(?:import\s+[^"']*from\s+|require\s*\()\s*["']([^"']+)["']""")
_JS_ROUTE_RE = re.compile(r"""\b(?:app|router)\.(get|post|put|patch|delete)\s*\(\s*["']([^"']+)["']""")
_SQL_TABLE_RE = re.compile(r"(?i)CREATE\s+TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?([A-Za-z_][\w.]*)")
_TOKEN_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]{1,}")
_CAMEL_RE = re.compile(r"(?<=[a-z0-9])(?=[A-Z])")
_BRANCH_NODES = (
    ast.If,
    ast.For,
    ast.AsyncFor,
    ast.While,
    ast.ExceptHandler,
    ast.With,
    ast.AsyncWith,
    ast.IfExp,
    ast.comprehension,
)


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _is_test_path(rel_posix: str) -> bool:
    low = rel_posix.lower()
    base = posixpath.basename(low)
    return (
        low.startswith("tests/")
        or "/tests/" in low
        or base.startswith("test_")
        or base.endswith(("_test.py", ".test.ts", ".test.tsx", ".test.js", ".spec.ts", ".spec.js"))
    )


def _is_sensitive_name(name: str) -> bool:
    return name == ".env" or name.startswith(".env.") or name.endswith((".pem", ".key", ".p12"))


def _tokenize(text: str) -> list[str]:
    out: list[str] = []
    for raw in _TOKEN_RE.findall(text):
        parts = _CAMEL_RE.sub(" ", raw).replace("_", " ").lower().split()
        out.extend(p for p in parts if len(p) >= 2)
        low = raw.lower()
        if len(low) >= 2 and len(parts) > 1:
            out.append(low)
    return out


def _cyclomatic_complexity(node: ast.AST) -> int:
    score = 1
    for child in ast.walk(node):
        if isinstance(child, _BRANCH_NODES):
            score += 1
        elif isinstance(child, ast.BoolOp):
            score += max(0, len(child.values) - 1)
    return score


def _extract_python_details(
    rel_posix: str, text: str
) -> tuple[list[IndexedSymbol], list[str], list[RepoEndpoint], list[RepoSchemaModel], int]:
    symbols: list[IndexedSymbol] = []
    imports: list[str] = []
    endpoints: list[RepoEndpoint] = []
    models: list[RepoSchemaModel] = []
    max_cc = 1
    try:
        tree = ast.parse(text, filename=rel_posix)
    except SyntaxError:
        return symbols, imports, endpoints, models, max_cc

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                imports.append(alias.name)
        elif isinstance(node, ast.ImportFrom) and node.module:
            prefix = "." * node.level
            imports.append(f"{prefix}{node.module}")
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            cc = _cyclomatic_complexity(node)
            max_cc = max(max_cc, cc)
            doc = (ast.get_docstring(node) or "").splitlines()[0][:180] if ast.get_docstring(node) else ""
            args = [a.arg for a in node.args.args[:8]]
            sig = f"{'async ' if isinstance(node, ast.AsyncFunctionDef) else ''}def {node.name}({', '.join(args)})"
            symbols.append(
                IndexedSymbol(
                    file_path=rel_posix,
                    name=node.name,
                    kind="async_function" if isinstance(node, ast.AsyncFunctionDef) else "function",
                    line_start=node.lineno,
                    line_end=getattr(node, "end_lineno", node.lineno),
                    complexity=cc,
                    signature=sig[:180],
                    docstring=doc,
                )
            )
            for dec in node.decorator_list:
                if (
                    isinstance(dec, ast.Call)
                    and isinstance(dec.func, ast.Attribute)
                    and dec.func.attr.lower() in ("get", "post", "put", "patch", "delete", "api_route")
                    and dec.args
                    and isinstance(dec.args[0], ast.Constant)
                    and isinstance(dec.args[0].value, str)
                ):
                    endpoints.append(
                        RepoEndpoint(
                            file_path=rel_posix,
                            method=dec.func.attr.upper(),
                            path=dec.args[0].value,
                            handler=node.name,
                            line=node.lineno,
                        )
                    )
        elif isinstance(node, ast.ClassDef):
            bases = [
                b.id if isinstance(b, ast.Name) else (b.attr if isinstance(b, ast.Attribute) else "")
                for b in node.bases
            ]
            doc = (ast.get_docstring(node) or "").splitlines()[0][:180] if ast.get_docstring(node) else ""
            symbols.append(
                IndexedSymbol(
                    file_path=rel_posix,
                    name=node.name,
                    kind="class",
                    line_start=node.lineno,
                    line_end=getattr(node, "end_lineno", node.lineno),
                    complexity=1,
                    signature=f"class {node.name}({', '.join(x for x in bases if x)})"[:180],
                    docstring=doc,
                )
            )
            if any(b in ("BaseModel", "Base", "Model", "SQLModel") for b in bases):
                fields = [
                    stmt.target.id
                    for stmt in node.body
                    if isinstance(stmt, ast.AnnAssign) and isinstance(stmt.target, ast.Name)
                ][:16]
                models.append(
                    RepoSchemaModel(
                        file_path=rel_posix,
                        name=node.name,
                        kind="pydantic_or_orm",
                        line=node.lineno,
                        fields=fields,
                    )
                )
    return symbols, sorted(set(imports)), endpoints, models, max_cc


def _extract_non_python_details(
    rel_posix: str, language: str, text: str
) -> tuple[list[IndexedSymbol], list[str], list[RepoEndpoint], list[RepoSchemaModel]]:
    symbols: list[IndexedSymbol] = []
    imports: list[str] = []
    endpoints: list[RepoEndpoint] = []
    models: list[RepoSchemaModel] = []
    if language in ("javascript", "typescript", "tsx"):
        imports = sorted(set(_JS_IMPORT_RE.findall(text)))
        for m in _JS_FUNC_RE.finditer(text):
            name = m.group(1) or m.group(2)
            ln = text.count("\n", 0, m.start()) + 1
            kind = "class" if m.group(2) else "function"
            symbols.append(
                IndexedSymbol(
                    file_path=rel_posix,
                    name=name,
                    kind=kind,
                    line_start=ln,
                    line_end=ln,
                    signature=m.group(0).strip()[:180],
                )
            )
        for m in _JS_ROUTE_RE.finditer(text):
            ln = text.count("\n", 0, m.start()) + 1
            endpoints.append(
                RepoEndpoint(file_path=rel_posix, method=m.group(1).upper(), path=m.group(2), line=ln)
            )
    if language in ("sql", "python"):
        for m in _SQL_TABLE_RE.finditer(text):
            ln = text.count("\n", 0, m.start()) + 1
            models.append(RepoSchemaModel(file_path=rel_posix, name=m.group(1), kind="sql_table", line=ln))
    return symbols, imports, endpoints, models


def _resolve_repo_import(source_file: str, imp: str, all_paths: set[str]) -> str | None:
    src_dir = posixpath.dirname(source_file)
    if imp.startswith("./") or imp.startswith("../"):
        joined = posixpath.normpath(posixpath.join(src_dir, imp))
        for cand in (
            joined,
            *(f"{joined}{ext}" for ext in (".ts", ".tsx", ".js", ".jsx", ".mjs", ".py")),
            *(f"{joined}/index{ext}" for ext in (".ts", ".tsx", ".js", ".jsx")),
            f"{joined}/__init__.py",
        ):
            if cand in all_paths and cand != source_file:
                return cand
    cleaned = imp.lstrip(".")
    mod_path = cleaned.replace(".", "/")
    if not mod_path:
        return None
    for cand in (
        f"{mod_path}.py",
        f"src/{mod_path}.py",
        f"{mod_path}/__init__.py",
        f"src/{mod_path}/__init__.py",
        posixpath.normpath(posixpath.join(src_dir, f"{mod_path}.py")),
    ):
        if cand in all_paths and cand != source_file:
            return cand
    return None


def _detect_cycles(edges: list[DependencyEdge]) -> list[list[str]]:
    adj: dict[str, set[str]] = defaultdict(set)
    for e in edges:
        if e.kind == "import":
            adj[e.source_file].add(e.target_file)
    cycles: list[list[str]] = []
    seen_sets: set[frozenset[str]] = set()
    state: dict[str, int] = {}
    stack: list[str] = []

    def dfs(u: str) -> None:
        state[u] = 1
        stack.append(u)
        for v in sorted(adj.get(u, ())):
            st = state.get(v, 0)
            if st == 0:
                dfs(v)
            elif st == 1 and v in stack:
                cyc = stack[stack.index(v) :]
                key = frozenset(cyc)
                if len(cyc) >= 2 and key not in seen_sets and len(cycles) < 12:
                    seen_sets.add(key)
                    cycles.append([*cyc, v])
        stack.pop()
        state[u] = 2

    for node in sorted(adj):
        if state.get(node, 0) == 0:
            dfs(node)
    return cycles


def _read_git_history(workspace: Path, limit: int = 12) -> list[dict[str, str]]:
    if not (workspace / ".git").exists():
        return []
    try:
        proc = subprocess.run(
            ["git", "log", f"-n{limit}", "--pretty=format:%H|%an|%aI|%s"],
            cwd=str(workspace),
            capture_output=True,
            text=True,
            timeout=5.0,
            shell=False,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return []
    if proc.returncode != 0:
        return []
    out: list[dict[str, str]] = []
    for line in proc.stdout.splitlines():
        parts = line.split("|", 3)
        if len(parts) == 4:
            out.append({"sha": parts[0][:12], "author": parts[1], "date": parts[2], "subject": parts[3][:160]})
    return out


class RepositoryIntelligenceEngine:
    """Persistent incremental repository index, dependency/impact analyzer, and hybrid code search."""

    def __init__(
        self,
        store: SQLiteCheckpointStore,
        *,
        max_files: int = 2_000,
        max_file_bytes: int = 262_144,
    ) -> None:
        self.store = store
        self.max_files = max_files
        self.max_file_bytes = max_file_bytes

    def _iter_safe_files(self, workspace: Path) -> list[tuple[str, Path]]:
        root = workspace.resolve()
        if not root.is_dir():
            raise SecurityPolicyError(f"workspace directory not found: {workspace}")
        found: list[tuple[str, Path]] = []
        for path in sorted(root.rglob("*")):
            if len(found) >= self.max_files:
                break
            if not path.is_file():
                continue
            rel_parts = path.relative_to(root).parts
            if any(part in _IGNORED_DIRS for part in rel_parts[:-1]):
                continue
            if _is_sensitive_name(path.name):
                continue
            try:
                resolved = path.resolve()
                resolved.relative_to(root)
            except (OSError, ValueError):
                continue
            if path.suffix.lower() not in _INDEX_EXTS and path.name not in _MANIFEST_NAMES:
                continue
            try:
                if path.stat().st_size > self.max_file_bytes:
                    continue
            except OSError:
                continue
            found.append((path.relative_to(root).as_posix(), resolved))
        return found

    def index_repository(self, repo_id: str, workspace: Path) -> RepoIndexSnapshot:
        """Incrementally index repository files, symbols, endpoints, schemas, and dependencies."""
        existing_hashes = self.store.get_repo_file_hashes(repo_id)
        discovered = self._iter_safe_files(workspace)
        seen_paths: set[str] = set()
        indexed_count = 0
        skipped_count = 0

        for rel_posix, abs_path in discovered:
            seen_paths.add(rel_posix)
            try:
                raw_bytes = abs_path.read_bytes()
            except OSError:
                continue
            if b"\x00" in raw_bytes[:1024]:
                continue
            digest = _sha256_bytes(raw_bytes)
            if existing_hashes.get(rel_posix) == digest:
                skipped_count += 1
                continue
            text = raw_bytes.decode("utf-8", errors="replace")
            lang = detect_language(rel_posix)
            is_test = _is_test_path(rel_posix)
            if lang == "python":
                symbols, imports, endpoints, models, max_cc = _extract_python_details(rel_posix, text)
            else:
                symbols, imports, endpoints, models = _extract_non_python_details(rel_posix, lang, text)
                max_cc = 1
            search_parts = [
                rel_posix,
                " ".join(s.name for s in symbols),
                " ".join(s.docstring for s in symbols if s.docstring),
                " ".join(ep.path for ep in endpoints),
                " ".join(m.name for m in models),
                text[:4_000],
            ]
            item = IndexedFile(
                repo_id=repo_id,
                file_path=rel_posix,
                sha256=digest,
                language=lang,
                size_bytes=len(raw_bytes),
                is_test=is_test,
                line_count=text.count("\n") + 1,
                max_complexity=max_cc,
                imports=imports,
                endpoints=endpoints,
                models=models,
                symbols=symbols,
                search_text="\n".join(search_parts)[:8_000],
            )
            self.store.upsert_repo_indexed_file(item)
            indexed_count += 1

        removed = sorted(set(existing_hashes) - seen_paths)
        if removed:
            self.store.delete_repo_indexed_files(repo_id, removed)

        # Rebuild directed dependency edges from the complete persisted file index.
        all_files = self.store.load_repo_indexed_files(repo_id)
        all_paths = {f.file_path for f in all_files}
        edges: list[DependencyEdge] = []
        edge_keys: set[tuple[str, str, str, str]] = set()
        for f in all_files:
            for imp in f.imports:
                dst = _resolve_repo_import(f.file_path, imp, all_paths)
                if dst:
                    key = (f.file_path, dst, "import", imp)
                    if key not in edge_keys:
                        edge_keys.add(key)
                        edges.append(DependencyEdge(source_file=f.file_path, target_file=dst, kind="import", symbol=imp))
        # Test-pair links by stem
        by_stem: dict[str, list[str]] = defaultdict(list)
        for f in all_files:
            stem = Path(f.file_path).stem.lower()
            if stem.startswith("test_"):
                stem = stem[5:]
            for sfx in ("_test", ".test", ".spec"):
                if stem.endswith(sfx):
                    stem = stem[: -len(sfx)]
            by_stem[stem].append(f.file_path)
        for stem, group in by_stem.items():
            if len(group) >= 2 and stem:
                for a in group:
                    for b in group:
                        if a < b and _is_test_path(a) != _is_test_path(b):
                            key = (a, b, "test_pair", stem)
                            if key not in edge_keys:
                                edge_keys.add(key)
                                edges.append(DependencyEdge(source_file=a, target_file=b, kind="test_pair", symbol=stem))
        self.store.replace_repo_edges(repo_id, edges)

        return self.summarize_index(
            repo_id,
            workspace=workspace,
            indexed_files=indexed_count,
            skipped_unchanged=skipped_count,
            removed_files=len(removed),
        )

    def summarize_index(
        self,
        repo_id: str,
        *,
        workspace: Path | None = None,
        indexed_files: int = 0,
        skipped_unchanged: int = 0,
        removed_files: int = 0,
    ) -> RepoIndexSnapshot:
        files = self.store.load_repo_indexed_files(repo_id)
        edges = self.store.load_repo_edges(repo_id)
        lang_counts = Counter(f.language for f in files)
        dirs = sorted({posixpath.dirname(f.file_path) or "." for f in files})[:80]
        endpoints = [ep for f in files for ep in f.endpoints]
        models = [m for f in files for m in f.models]
        tests = sorted(f.file_path for f in files if f.is_test)
        manifests = sorted(f.file_path for f in files if posixpath.basename(f.file_path) in _MANIFEST_NAMES)
        total_symbols = self.store.count_repo_symbols(repo_id)

        py_files = [f for f in files if f.language == "python"]
        avg_lines = round(sum(f.line_count for f in files) / len(files), 1) if files else 0.0
        has_async = sum(1 for f in py_files if "async def" in f.search_text)
        conventions: dict[str, Any] = {
            "avg_file_lines": avg_lines,
            "python_files": len(py_files),
            "python_async_ratio": round(has_async / len(py_files), 2) if py_files else 0.0,
            "test_framework_hint": "pytest" if any("pytest" in f.search_text for f in files if f.is_test) else "unknown",
            "search_backend": "sqlite-tfidf-ngram-hybrid",
        }
        commits = _read_git_history(workspace) if workspace else []
        return RepoIndexSnapshot(
            repo_id=repo_id,
            total_files=len(files),
            indexed_files=indexed_files,
            skipped_unchanged=skipped_unchanged,
            removed_files=removed_files,
            languages=dict(lang_counts),
            directories=dirs,
            total_symbols=total_symbols,
            dependency_edges=len(edges),
            endpoints=endpoints[:100],
            models=models[:100],
            test_files=tests[:100],
            dependency_manifests=manifests,
            conventions=conventions,
            recent_commits=commits,
        )

    def search(self, repo_id: str, query: str, *, top_k: int = 8) -> list[SearchHit]:
        """Hybrid TF-IDF token + character bigram cosine similarity search over the repo index."""
        q_tokens = _tokenize(query)
        if not q_tokens:
            return []
        files = self.store.load_repo_indexed_files(repo_id)
        if not files:
            return []
        doc_tokens: list[Counter[str]] = []
        df: Counter[str] = Counter()
        for f in files:
            cnt = Counter(_tokenize(f.search_text))
            doc_tokens.append(cnt)
            for tok in cnt:
                df[tok] += 1

        n_docs = len(files)
        q_cnt = Counter(q_tokens)
        q_vec: dict[str, float] = {}
        for tok, freq in q_cnt.items():
            idf = math.log((n_docs + 1) / (df.get(tok, 0) + 1)) + 1.0
            q_vec[tok] = (1.0 + math.log(freq)) * idf
        q_norm = math.sqrt(sum(v * v for v in q_vec.values())) or 1.0

        hits: list[SearchHit] = []
        for f, cnt in zip(files, doc_tokens, strict=True):
            dot = 0.0
            d_sq = 0.0
            for tok, freq in cnt.items():
                idf = math.log((n_docs + 1) / (df.get(tok, 0) + 1)) + 1.0
                w = (1.0 + math.log(freq)) * idf
                d_sq += w * w
                if tok in q_vec:
                    dot += w * q_vec[tok]
            if dot <= 0.0:
                continue
            score = dot / ((math.sqrt(d_sq) or 1.0) * q_norm)
            # Mild boost for exact path/symbol substring match
            ql = query.lower()
            if ql in f.file_path.lower():
                score = min(1.0, score + 0.15)
            matched_syms = [
                s.name for s in self.store.load_repo_symbols(repo_id, f.file_path) if any(t in s.name.lower() for t in q_tokens)
            ][:6]
            snippet = f.search_text.replace("\n", " ")[:200]
            hits.append(
                SearchHit(
                    file_path=f.file_path,
                    language=f.language,
                    score=round(score, 4),
                    matched_symbols=matched_syms,
                    snippet=snippet,
                )
            )
        hits.sort(key=lambda h: h.score, reverse=True)
        return hits[: max(1, min(50, top_k))]

    def analyze_change_impact(
        self,
        repo_id: str,
        changed_files: list[str],
        *,
        changed_dependencies: list[str] | None = None,
    ) -> ChangeImpactReport:
        """Compute transitive dependents, impacted endpoints/models, related tests, cycles, and coupling."""
        files = {f.file_path: f for f in self.store.load_repo_indexed_files(repo_id)}
        edges = self.store.load_repo_edges(repo_id)
        rev_adj: dict[str, set[str]] = defaultdict(set)
        fan_in: Counter[str] = Counter()
        fan_out: Counter[str] = Counter()
        test_links: dict[str, set[str]] = defaultdict(set)
        for e in edges:
            if e.kind == "import":
                rev_adj[e.target_file].add(e.source_file)
                fan_in[e.target_file] += 1
                fan_out[e.source_file] += 1
            elif e.kind == "test_pair":
                test_links[e.source_file].add(e.target_file)
                test_links[e.target_file].add(e.source_file)

        changed_set = set(changed_files)
        impacted: set[str] = set()
        frontier = list(changed_set)
        for _ in range(3):
            next_frontier: list[str] = []
            for cur in frontier:
                for caller in rev_adj.get(cur, ()):
                    if caller not in changed_set and caller not in impacted:
                        impacted.add(caller)
                        next_frontier.append(caller)
            frontier = next_frontier

        scope = changed_set | impacted
        endpoints: list[RepoEndpoint] = []
        models: list[RepoSchemaModel] = []
        related_tests: set[str] = set()
        missing_tests: list[str] = []

        for path in sorted(scope):
            meta = files.get(path)
            if not meta:
                continue
            endpoints.extend(meta.endpoints)
            models.extend(meta.models)
            for linked in test_links.get(path, ()):
                if _is_test_path(linked):
                    related_tests.add(linked)
            if path in changed_set and meta.language in ("python", "javascript", "typescript", "tsx") and not meta.is_test:
                has_test = any(_is_test_path(x) for x in test_links.get(path, ())) or any(
                    Path(path).stem.lower() in f.file_path.lower() and f.is_test for f in files.values()
                )
                if not has_test:
                    missing_tests.append(path)

        high_coupling = []
        for path in sorted(scope):
            tot = fan_in[path] + fan_out[path]
            if tot >= 5:
                high_coupling.append(
                    {"file_path": path, "fan_in": fan_in[path], "fan_out": fan_out[path], "total": tot}
                )
        high_coupling.sort(key=lambda d: int(d["total"]), reverse=True)

        return ChangeImpactReport(
            changed_files=sorted(changed_set),
            impacted_dependents=sorted(impacted),
            impacted_endpoints=endpoints[:40],
            impacted_models=models[:40],
            related_tests=sorted(related_tests),
            files_missing_tests=sorted(missing_tests),
            changed_dependencies=sorted(set(changed_dependencies or [])),
            dependency_cycles=_detect_cycles(edges),
            high_coupling_modules=high_coupling[:15],
        )

    def dump_context_summary(self, repo_id: str, changed_files: list[str]) -> dict[str, Any]:
        """Return compact structured JSON context shared across all specialized agents."""
        snap = self.summarize_index(repo_id)
        impact = self.analyze_change_impact(repo_id, changed_files)
        return {
            "repo_id": repo_id,
            "total_files": snap.total_files,
            "languages": snap.languages,
            "conventions": snap.conventions,
            "endpoints_count": len(snap.endpoints),
            "models_count": len(snap.models),
            "changed_files": impact.changed_files,
            "impacted_dependents": impact.impacted_dependents[:20],
            "files_missing_tests": impact.files_missing_tests[:20],
            "dependency_cycles": impact.dependency_cycles[:5],
        }


def extract_manifest_changes(diff_files: list[str]) -> list[str]:
    """Identify changed dependency manifests from a list of modified paths."""
    return sorted(p for p in diff_files if posixpath.basename(p) in _MANIFEST_NAMES)


def summarize_json(obj: Any) -> str:
    return json.dumps(obj, sort_keys=True)
