# Phase 3 Benchmark Results

Command: `.venv/Scripts/python.exe benchmarks/phase3_bench.py`

Host: Windows 11 (AMD64), Python 3.14.3, local developer host.

> These measurements use a deterministic simulated-latency provider and the offline mock provider. They measure orchestration concurrency, cache call elimination, and deduplication only. They do not measure real LLM speed, real LLM accuracy, or live vendor latency.

| Metric | Measured value |
|---|---|
| Simulated model latency per call | 0.120 s |
| Sequential 3-agent wall time (`max_parallel_agents=1`) | 0.3708 s |
| Parallel 3-agent wall time (`max_parallel_agents=3`) | 0.1307 s |
| Parallel wall-clock speedup | 2.84x |
| First-run provider calls (mock provider) | 5 |
| Repeat-run provider calls (cache hit) | 0 |
| Repeat-run cache hit | true |
| Redundant repeat-run model call reduction | 100.0% |
| Changed-policy provider calls | 5 |
| Changed-policy cache hit | false |
| Cross-agent duplicate reduction (5 raw -> 1 retained) | 80.0% (4 merged) |

Raw JSON is written to `benchmarks/runs/phase3-bench.json` when the script runs; that folder is gitignored and regenerated on demand. The target of 30%+ redundant model calls reduced is met for exact repeat reviews in this local test; it is not a guarantee for every workload.
