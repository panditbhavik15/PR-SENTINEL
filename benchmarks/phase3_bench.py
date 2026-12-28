"""Phase 3 performance benchmarks: bounded agent concurrency and review result caching.

Uses a deterministic latency provider (not a real LLM) so results measure orchestration
overhead and model-call reduction, not model intelligence or real-provider speed.
"""

from __future__ import annotations

import json
import platform
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

from pr_sentinel.config import (
    PerformanceConfig,
    ReviewIntelligenceConfig,
    ReviewPolicyConfig,
)
from pr_sentinel.core.diff_normalizer import parse_unified_diff
from pr_sentinel.core.engine import ReviewEngine
from pr_sentinel.core.models import ChangeRequest, RepositoryRef
from pr_sentinel.providers.llm.base import ProviderHealth, StructuredModelResponse, TokenCount
from pr_sentinel.providers.llm.mock import MockModelProvider
from pr_sentinel.storage.sqlite_store import SQLiteCheckpointStore


def _diff() -> Any:
    raw = "\n".join(
        [
            "diff --git a/app.py b/app.py",
            "--- /dev/null",
            "+++ b/app.py",
            "@@ -0,0 +1,5 @@",
            "+def check(x):",
            "+    if x == None:",
            "+        return 1",
            "+    return x",
        ]
    )
    change = ChangeRequest(
        provider="local",
        repo=RepositoryRef(provider="local", repo_id="bench", display_name="bench/repo"),
        base_sha="a" * 40,
        head_sha="b" * 40,
    )
    return parse_unified_diff(raw, change)


class _LatencyProvider:
    provider_id = "bench-latency"
    model_name = "simulated-latency"
    max_context_tokens = 8_192
    is_external_egress = False

    def __init__(self, latency_s: float) -> None:
        self.latency_s = latency_s
        self.calls = 0

    def count_tokens(self, text: str) -> TokenCount:
        return TokenCount(tokens=max(1, len(text.split())), estimated=True)

    def healthcheck(self) -> ProviderHealth:
        return ProviderHealth(True, self.provider_id, self.model_name)

    def generate_structured(
        self,
        *,
        system_prompt: str,
        user_payload: str,
        json_schema: dict[str, Any],
        timeout_s: float,
    ) -> StructuredModelResponse:
        del system_prompt, user_payload, json_schema, timeout_s
        self.calls += 1
        time.sleep(self.latency_s)
        return StructuredModelResponse('{"findings":[]}', {"findings": []}, 100, 10, int(self.latency_s * 1000), tokens_estimated=True)


def _run_agents(max_parallel: int, latency_s: float) -> dict[str, Any]:
    provider = _LatencyProvider(latency_s)
    t0 = time.monotonic()
    result = ReviewEngine(
        model_provider=provider,
        intelligence=ReviewIntelligenceConfig(
            agents=["security", "bug_detection", "performance"],
            max_parallel_agents=max_parallel,
            fix_generation_enabled=False,
            memory_enabled=False,
        ),
        performance=PerformanceConfig(cache_enabled=False, parse_cache_enabled=False),
    ).review(_diff())
    wall = time.monotonic() - t0
    return {
        "max_parallel_agents": max_parallel,
        "provider_calls": provider.calls,
        "wall_time_s": round(wall, 4),
        "inference_time_s": round(result.metrics.inference_time_s, 4),
        "status": result.status,
    }


def run_phase3_benchmarks(
    *,
    latency_s: float = 0.12,
    out_dir: Path | None = None,
) -> dict[str, Any]:
    sequential = _run_agents(1, latency_s)
    parallel = _run_agents(3, latency_s)
    speedup = round(sequential["wall_time_s"] / max(0.0001, parallel["wall_time_s"]), 2)

    with tempfile.TemporaryDirectory() as td:
        db = Path(td) / "cache.db"
        store = SQLiteCheckpointStore(db)
        try:
            first_provider = MockModelProvider()
            first = ReviewEngine(
                model_provider=first_provider,
                checkpoint_store=store,
                intelligence=ReviewIntelligenceConfig(fix_generation_enabled=False, memory_enabled=False),
            ).review(_diff())
            second_provider = MockModelProvider()
            second = ReviewEngine(
                model_provider=second_provider,
                checkpoint_store=store,
                intelligence=ReviewIntelligenceConfig(fix_generation_enabled=False, memory_enabled=False),
            ).review(_diff())
            third_provider = MockModelProvider()
            third = ReviewEngine(
                model_provider=third_provider,
                policy=ReviewPolicyConfig(max_findings=50),
                checkpoint_store=store,
                intelligence=ReviewIntelligenceConfig(fix_generation_enabled=False, memory_enabled=False),
            ).review(_diff())
        finally:
            store.close()

    canned = [
        {
            "category": "type_null",
            "title": "Unsafe comparison to None using ==",
            "description": "Uses == instead of is None.",
            "file_path": "app.py",
            "line_start": 2,
            "line_end": 2,
            "evidence_snippet": "if x == None:",
            "why_it_matters": "Custom equality can hide bugs.",
            "severity": "low",
            "confidence_label": "low",
        }
    ]
    dedup_provider = MockModelProvider(canned_findings=canned)
    dedup_result = ReviewEngine(
        model_provider=dedup_provider,
        intelligence=ReviewIntelligenceConfig(
            fix_generation_enabled=False, memory_enabled=False
        ),
        performance=PerformanceConfig(cache_enabled=False, parse_cache_enabled=False),
    ).review(_diff())

    calls_first = first_provider.calls
    calls_cached = second_provider.calls
    redundant_reduction_pct = (
        round(((calls_first - calls_cached) / calls_first) * 100.0, 2) if calls_first else 0.0
    )
    payload: dict[str, Any] = {
        "benchmark_type": "deterministic_orchestration_simulated_latency",
        "disclaimer": (
            "Latency provider sleeps a fixed duration and returns no findings; this measures "
            "thread-pool concurrency, not real LLM speed. Mock provider cache test measures "
            "call elimination only, not real-LLM accuracy."
        ),
        "host": {
            "python": sys.version.split()[0],
            "platform": platform.platform(),
            "machine": platform.machine(),
        },
        "agent_latency_s": latency_s,
        "sequential": sequential,
        "parallel": parallel,
        "parallel_wall_speedup": speedup,
        "cache": {
            "first_run_provider_calls": calls_first,
            "repeat_run_provider_calls": calls_cached,
            "repeat_run_cache_hit": bool(second.metadata.get("cache_hit")),
            "redundant_model_call_reduction_pct": redundant_reduction_pct,
            "changed_policy_provider_calls": third_provider.calls,
            "changed_policy_cache_hit": bool(third.metadata.get("cache_hit")),
            "first_run_duplicates_merged": first.metrics.duplicates_merged,
        },
        "cross_agent_dedup": {
            "raw_findings_from_5_agents": len(canned) * 5,
            "retained_findings": len(dedup_result.findings),
            "duplicates_merged": dedup_result.metrics.duplicates_merged,
            "duplicate_reduction_pct": round(
                ((len(canned) * 5 - len(dedup_result.findings)) / (len(canned) * 5)) * 100.0, 2
            ),
        },
    }
    if out_dir is not None:
        out_dir.mkdir(parents=True, exist_ok=True)
        (out_dir / "phase3-bench.json").write_text(json.dumps(payload, indent=2), encoding="utf-8")
        md = "\n".join(
            [
                "# Phase 3 Benchmark Results",
                "",
                "> Simulated-latency orchestration benchmark. Not a real LLM speed claim.",
                "",
                "| Metric | Value |",
                "|---|---|",
                f"| Simulated model latency per call | {latency_s:.3f} s |",
                f"| Sequential 3-agent wall time | {sequential['wall_time_s']} s |",
                f"| Parallel (3 workers) 3-agent wall time | {parallel['wall_time_s']} s |",
                f"| Parallel wall-clock speedup | {speedup}x |",
                f"| First-run provider calls | {calls_first} |",
                f"| Repeat-run provider calls (cache hit) | {calls_cached} |",
                f"| Redundant repeat-run call reduction | {redundant_reduction_pct}% |",
                f"| Changed-policy provider calls | {third_provider.calls} |",
                f"| Cross-agent duplicate reduction | {payload['cross_agent_dedup']['duplicate_reduction_pct']}% ({len(canned) * 5} raw -> {len(dedup_result.findings)} retained) |",
                f"| `status` | {first.status} / {second.status} / {third.status} |",
                "",
            ]
        )
        (out_dir / "phase3-bench.md").write_text(md, encoding="utf-8")
    return payload


if __name__ == "__main__":
    result = run_phase3_benchmarks(out_dir=Path("benchmarks/runs"))
    print(json.dumps(result, indent=2))
