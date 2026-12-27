"""Reproducible benchmark runner writing honest JSON + Markdown reports."""

from __future__ import annotations

import json
import platform
import sys
import time
from pathlib import Path
from typing import Any

from benchmarks.fixtures import GroundTruthDefect, generate_tiered_diff
from pr_sentinel.config import LimitsConfig, SentinelConfig
from pr_sentinel.core.engine import ReviewEngine
from pr_sentinel.providers.llm.base import ModelProvider
from pr_sentinel.providers.llm.mock import MockModelProvider
from pr_sentinel.providers.llm.ollama import OllamaModelProvider
from pr_sentinel.providers.llm.openai_compat import OpenAICompatibleProvider


def _score_against_truth(
    findings: list[dict[str, Any]], truth: list[GroundTruthDefect]
) -> dict[str, Any]:
    matched_truth: set[int] = set()
    tp = 0
    for f in findings:
        for idx, gt in enumerate(truth):
            if idx in matched_truth:
                continue
            if f["file_path"] == gt.file_path and abs(int(f["line_start"]) - gt.line) <= 2:
                matched_truth.add(idx)
                tp += 1
                break
    fp = max(0, len(findings) - tp)
    fn = max(0, len(truth) - len(matched_truth))
    precision = tp / (tp + fp) if (tp + fp) else 0.0
    recall = tp / (tp + fn) if (tp + fn) else 0.0
    f1 = (2 * precision * recall / (precision + recall)) if (precision + recall) else 0.0
    return {
        "tp": tp,
        "fp": fp,
        "fn": fn,
        "precision": round(precision, 4),
        "recall": round(recall, 4),
        "f1": round(f1, 4),
        "fp_rate": round(fp / (tp + fp), 4) if (tp + fp) else 0.0,
    }


def _make_provider(name: str, model_name: str | None, cfg: SentinelConfig) -> ModelProvider:
    if name == "mock":
        return MockModelProvider()
    if name == "ollama":
        return OllamaModelProvider(base_url=cfg.ollama_base_url, model_name=model_name or cfg.model_name)
    return OpenAICompatibleProvider(
        base_url=cfg.openai_compat_base_url,
        model_name=model_name or cfg.model_name,
        api_key=cfg.openai_compat_api_key.get_secret_value(),
    )


def run_benchmark_suite(
    *,
    tiers: list[int],
    out_dir: Path,
    model_provider_name: str = "mock",
    model_name: str | None = None,
    cfg: SentinelConfig | None = None,
) -> dict[str, Any]:
    """Execute tiered pipeline benchmarks and persist raw JSON + summary Markdown."""
    active_cfg = cfg or SentinelConfig()
    out_dir.mkdir(parents=True, exist_ok=True)
    rows: list[dict[str, Any]] = []

    for tier in tiers:
        diff, truth = generate_tiered_diff(tier)
        actual_lines = sum(f.total_changed_lines for f in diff.files)
        provider = _make_provider(model_provider_name, model_name, active_cfg)
        limits = LimitsConfig(max_batches=2_000, batch_token_budget=6_000)
        engine = ReviewEngine(model_provider=provider, limits=limits, offline=active_cfg.offline)
        t0 = time.monotonic()
        result = engine.review(diff)
        wall = time.monotonic() - t0
        findings_json = [f.model_dump(mode="json") for f in result.findings]
        scores = _score_against_truth(findings_json, truth)
        c = result.completeness
        row = {
            "target_lines": tier,
            "actual_changed_lines": actual_lines,
            "model_provider": model_provider_name,
            "model_name": provider.model_name,
            "status": result.status,
            "partial": result.partial,
            "wall_time_s": round(wall, 4),
            "s_per_1k_lines": round((wall / max(1, actual_lines)) * 1000.0, 4),
            "tokens_in": result.metrics.tokens_in,
            "tokens_out": result.metrics.tokens_out,
            "tokens_estimated": result.metrics.tokens_estimated,
            "batches_total": result.metrics.batches_total,
            "batches_succeeded": result.metrics.batches_succeeded,
            "batches_failed": result.metrics.batches_failed,
            "duplicates_merged": result.metrics.duplicates_merged,
            "evidence_rejected": result.metrics.evidence_rejected,
            "completeness": c.model_dump(mode="json"),
            "seeded_quality_mock_only" if model_provider_name == "mock" else "quality": scores,
            "findings_count": len(result.findings),
            "injection_signals": result.metadata.get("injection_signals_count", 0),
        }
        rows.append(row)
        print(
            f"[tier {tier:6d} -> {actual_lines:6d} lines] status={result.status} "
            f"files={c.total_files} (REV={c.reviewed_files} EXC={c.excluded_files} FAIL={c.failed_files} PEND={c.pending_files}) "
            f"batches={result.metrics.batches_succeeded}/{result.metrics.batches_total} "
            f"wall={wall:.3f}s ({row['s_per_1k_lines']:.3f}s/1k) dup_merged={result.metrics.duplicates_merged} findings={len(result.findings)}"
        )

    payload = {
        "benchmark_type": "synthetic_pipeline_mock" if model_provider_name == "mock" else "real_model_synthetic_fixture",
        "disclaimer": (
            "Measured on deterministic synthetic unified-diff fixtures. "
            "Mock-provider precision/recall validates pipeline plumbing only — NOT real LLM accuracy."
            if model_provider_name == "mock"
            else "Measured on synthetic fixture diff with configured live model provider."
        ),
        "host": {
            "python": sys.version.split()[0],
            "platform": platform.platform(),
            "machine": platform.machine(),
        },
        "tiers": rows,
    }
    raw_path = out_dir / f"bench_{model_provider_name}.json"
    raw_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    print(f"Saved raw benchmark output to {raw_path}")
    return payload
