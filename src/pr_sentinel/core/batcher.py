"""Context-aware, token-budgeted batch builder preserving AST units and metadata."""

from __future__ import annotations

import hashlib
import json
import math

from pr_sentinel.core.models import (
    BatchFileSlice,
    ChangeGroup,
    FileDiff,
    InterfaceContractDigest,
    ReviewBatch,
    SymbolInfo,
)


def estimate_tokens(text: str) -> int:
    """Conservative char-based token estimate (with 15% safety margin)."""
    if not text:
        return 0
    return int(math.ceil((len(text) / 3.6) * 1.15))


def _render_file_context(file_diff: FileDiff, symbols: list[SymbolInfo]) -> str:
    """Include patch hunks plus changed-symbol metadata for context-aware review."""
    parts = [f"### FILE: {file_diff.file_path} ({file_diff.change_type}, lang={file_diff.language})"]
    if file_diff.old_path:
        parts.append(f"Renamed/copied from: {file_diff.old_path}")
    changed_syms = [s for s in symbols if s.changed and s.kind != "import"]
    imports = [s.name for s in symbols if s.kind == "import"]
    if imports:
        parts.append("Imports: " + ", ".join(imports[:20]))
    if changed_syms:
        parts.append("Changed symbols: " + "; ".join(f"{s.kind} {s.name} (L{s.line_start}-L{s.line_end})" for s in changed_syms[:20]))
    parts.append(file_diff.to_patch_text())
    return "\n".join(parts)


def _split_text_with_overlap(text: str, budget_tokens: int, *, overlap_lines: int = 8) -> list[str]:
    """Split oversized file content cleanly at line/blank-line boundaries with overlap."""
    lines = text.splitlines()
    if not lines:
        return [text]
    chunks: list[str] = []
    start = 0
    while start < len(lines):
        acc: list[str] = []
        tokens = 0
        idx = start
        while idx < len(lines):
            ln_tok = estimate_tokens(lines[idx] + "\n")
            if acc and tokens + ln_tok > budget_tokens:
                break
            acc.append(lines[idx])
            tokens += ln_tok
            idx += 1
        # Prefer breaking near a blank line / def / class boundary in the last 15 lines.
        if idx < len(lines) and len(acc) > 20:
            for back in range(1, min(15, len(acc) - 10)):
                candidate = acc[-back].strip()
                if candidate == "" or candidate.startswith(("def ", "async def ", "class ", "function ", "export ")):
                    cut = len(acc) - back
                    acc = acc[:cut]
                    idx = start + cut
                    break
        chunks.append("\n".join(acc))
        if idx >= len(lines):
            break
        start = max(start + 1, idx - overlap_lines)
    return chunks


def _batch_hash(files: list[BatchFileSlice], digests: list[InterfaceContractDigest], prompt_version: str) -> str:
    payload = {
        "prompt_version": prompt_version,
        "files": [
            {"p": f.file_path, "part": f.split_part, "tot": f.split_total, "c": f.content}
            for f in files
        ],
        "digests": [d.model_dump() for d in digests],
    }
    raw = json.dumps(payload, sort_keys=True).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:24]


def build_review_batches(
    groups: list[ChangeGroup],
    diffs_by_path: dict[str, FileDiff],
    symbols_by_path: dict[str, list[SymbolInfo]],
    contract_digests: list[InterfaceContractDigest],
    *,
    batch_token_budget: int = 6_000,
    output_headroom_ratio: float = 0.30,
    prompt_version: str = "v1.0",
    max_batches: int = 200,
) -> tuple[list[ReviewBatch], list[str]]:
    """Pack logical groups into context-aware, token-budgeted batches.

    Returns ``(batches, overflow_file_paths)`` — overflow files are NEVER silently dropped;
    the caller marks them explicitly in the File-Status Ledger!
    """
    usable_budget = max(256, int(batch_token_budget * (1.0 - output_headroom_ratio)))
    batches: list[ReviewBatch] = []
    overflow_files: list[str] = []
    batch_num = 0

    for group in groups:
        current_slices: list[BatchFileSlice] = []
        current_tokens = 0

        def _flush(group_id: str = group.group_id) -> bool:
            nonlocal batch_num, current_slices, current_tokens
            if not current_slices:
                return True
            if len(batches) >= max_batches:
                overflow_files.extend(s.file_path for s in current_slices)
                current_slices = []
                current_tokens = 0
                return False
            batch_num += 1
            unique_paths = list(dict.fromkeys(s.file_path for s in current_slices))
            batches.append(
                ReviewBatch(
                    batch_id=f"batch-{batch_num:04d}",
                    group_id=group_id,
                    batch_kind="individual",
                    files=current_slices,
                    file_paths=unique_paths,
                    token_estimate=current_tokens,
                    input_hash=_batch_hash(current_slices, [], prompt_version),
                )
            )
            current_slices = []
            current_tokens = 0
            return True

        for fpath in group.file_paths:
            fdiff = diffs_by_path[fpath]
            syms = symbols_by_path.get(fpath, [])
            rendered = _render_file_context(fdiff, syms)
            est = estimate_tokens(rendered)
            sym_names = [s.name for s in syms if s.changed and s.kind != "import"][:20]

            if est <= usable_budget:
                if current_slices and current_tokens + est > usable_budget:
                    if not _flush():
                        overflow_files.append(fpath)
                        continue
                current_slices.append(
                    BatchFileSlice(
                        file_path=fpath,
                        content=rendered,
                        language=fdiff.language,
                        symbols=sym_names,
                    )
                )
                current_tokens += est
            else:
                if not _flush():
                    overflow_files.append(fpath)
                    continue
                parts = _split_text_with_overlap(rendered, max(200, usable_budget - 60))
                total_parts = len(parts)
                for part_idx, chunk in enumerate(parts, start=1):
                    if len(batches) >= max_batches:
                        overflow_files.append(fpath)
                        break
                    b_slice = BatchFileSlice(
                        file_path=fpath,
                        content=chunk,
                        language=fdiff.language,
                        split_part=part_idx,
                        split_total=total_parts,
                        symbols=sym_names,
                    )
                    batch_num += 1
                    batches.append(
                        ReviewBatch(
                            batch_id=f"batch-{batch_num:04d}",
                            group_id=group.group_id,
                            batch_kind="individual",
                            files=[b_slice],
                            file_paths=[fpath],
                            token_estimate=estimate_tokens(chunk),
                            input_hash=_batch_hash([b_slice], [], prompt_version),
                        )
                    )
        _flush()

    # Add cross-file contract digest pass when multiple files have linked changed interfaces.
    if len(contract_digests) >= 2 and len(batches) < max_batches:
        cross_digests: list[InterfaceContractDigest] = []
        cross_tokens = 0
        for digest in contract_digests:
            d_tok = estimate_tokens(digest.model_dump_json())
            if cross_digests and cross_tokens + d_tok > usable_budget:
                if len(batches) >= max_batches:
                    break
                batch_num += 1
                batches.append(
                    ReviewBatch(
                        batch_id=f"batch-{batch_num:04d}",
                        group_id="cross-file",
                        batch_kind="cross_file",
                        file_paths=[d.file_path for d in cross_digests],
                        token_estimate=cross_tokens,
                        input_hash=_batch_hash([], cross_digests, prompt_version),
                        contract_digests=cross_digests,
                    )
                )
                cross_digests = []
                cross_tokens = 0
            cross_digests.append(digest)
            cross_tokens += d_tok
        if cross_digests and len(batches) < max_batches:
            batch_num += 1
            batches.append(
                ReviewBatch(
                    batch_id=f"batch-{batch_num:04d}",
                    group_id="cross-file",
                    batch_kind="cross_file",
                    file_paths=[d.file_path for d in cross_digests],
                    token_estimate=cross_tokens,
                    input_hash=_batch_hash([], cross_digests, prompt_version),
                    contract_digests=cross_digests,
                )
            )

    return batches, sorted(set(overflow_files))
