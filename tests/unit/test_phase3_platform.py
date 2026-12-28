"""Phase 3 tests: routing, fallback, retries, rate limits, parallel agents, caches, CI status, workflows."""

from __future__ import annotations

import json
import threading
import time
from pathlib import Path
from typing import Any

import httpx
import pytest
import yaml

from pr_sentinel.ci.status import (
    AI_REVIEW_CONTEXT,
    CIStatusDecision,
    map_review_to_ci_status,
    publish_github_commit_status,
)
from pr_sentinel.config import (
    CIPolicyConfig,
    ModelRouteTarget,
    ModelRoutingConfig,
    PerformanceConfig,
    ReviewIntelligenceConfig,
    ReviewPolicyConfig,
    SentinelConfig,
    load_config,
)
from pr_sentinel.core.diff_normalizer import parse_unified_diff
from pr_sentinel.core.engine import ReviewEngine
from pr_sentinel.core.models import (
    ChangeRequest,
    FindingStatus,
    RepositoryRef,
    ReviewFinding,
    ReviewResult,
)
from pr_sentinel.errors import (
    ConfigError,
    ModelOutputError,
    ModelTimeoutError,
    ModelUnavailableError,
    ProviderAuthError,
    ProviderError,
    ProviderRateLimitError,
    SecurityPolicyError,
)
from pr_sentinel.performance.cache import BoundedTTLCache, ParseResultCache
from pr_sentinel.providers.llm.anthropic import AnthropicModelProvider
from pr_sentinel.providers.llm.factory import build_provider
from pr_sentinel.providers.llm.gemini import GeminiModelProvider
from pr_sentinel.providers.llm.mock import MockModelProvider
from pr_sentinel.providers.llm.prompts import FINDING_BATCH_SCHEMA
from pr_sentinel.providers.llm.router import ModelRouter, classify_prompt_role
from pr_sentinel.storage.sqlite_store import SQLiteCheckpointStore


def _diff(display_name: str = "org/repo") -> Any:
    raw = "\n".join(
        [
            "diff --git a/app.py b/app.py",
            "--- /dev/null",
            "+++ b/app.py",
            "@@ -0,0 +1,4 @@",
            "+def check(x):",
            "+    if x == None:",
            "+        return 1",
            "+    return x",
        ]
    )
    change = ChangeRequest(
        provider="local",
        repo=RepositoryRef(provider="local", repo_id="r", display_name=display_name),
        base_sha="a" * 40,
        head_sha="b" * 40,
    )
    return parse_unified_diff(raw, change)


class _ScriptedProvider:
    is_external_egress = False
    max_context_tokens = 8_192

    def __init__(self, name: str, outcomes: list[Exception | None] | None = None) -> None:
        self.provider_id = "scripted"
        self.model_name = name
        self.outcomes = list(outcomes or [])
        self.calls = 0

    def count_tokens(self, text: str) -> Any:
        from pr_sentinel.providers.llm.base import TokenCount

        return TokenCount(tokens=len(text.split()), estimated=True)

    def healthcheck(self) -> Any:
        from pr_sentinel.providers.llm.base import ProviderHealth

        return ProviderHealth(True, self.provider_id, self.model_name)

    def generate_structured(self, *, system_prompt: str, user_payload: str, json_schema: dict[str, Any], timeout_s: float) -> Any:
        del system_prompt, user_payload, json_schema, timeout_s
        from pr_sentinel.providers.llm.base import StructuredModelResponse

        self.calls += 1
        if self.outcomes:
            outcome = self.outcomes.pop(0)
            if outcome is not None:
                raise outcome
        return StructuredModelResponse('{"findings":[]}', {"findings": []}, 11, 4, 12, tokens_estimated=True)


def _router_config(**overrides: Any) -> ModelRoutingConfig:
    data: dict[str, Any] = {
        "fast": ModelRouteTarget(provider="mock", model="fast"),
        "standard": ModelRouteTarget(provider="mock", model="standard"),
        "deep": ModelRouteTarget(provider="mock", model="deep"),
        "security": ModelRouteTarget(provider="mock", model="security"),
        "fallbacks": [],
        "retry_attempts": 2,
        "backoff_base_s": 0.5,
        "backoff_max_s": 8.0,
    }
    data.update(overrides)
    return ModelRoutingConfig.model_validate(data)


def test_model_router_roles_fallback_retry_rate_limit_and_stats() -> None:
    assert classify_prompt_role("AGENT ROLE: security", "") == "security"
    assert classify_prompt_role("AGENT ROLE: bug_detection", "") == "deep"
    assert classify_prompt_role("AGENT ROLE: architecture", "") == "deep"
    assert classify_prompt_role("AGENT ROLE: performance", "") == "fast"
    assert classify_prompt_role("FIX GENERATION task", "") == "deep"
    assert classify_prompt_role("plain review", "") == "standard"

    providers: dict[str, _ScriptedProvider] = {}
    sleeps: list[float] = []

    def factory(provider: str, model: str) -> _ScriptedProvider:
        del provider
        if model not in providers:
            providers[model] = _ScriptedProvider(model)
        return providers[model]

    router = ModelRouter(
        _router_config(fallbacks=[ModelRouteTarget(provider="ollama", model="fallback")]),
        provider_factory=factory,
        sleep_fn=sleeps.append,
        jitter_fn=lambda _upper: 0.0,
    )
    providers["deep"] = _ScriptedProvider("deep", [ModelTimeoutError("slow")])
    providers["security"] = _ScriptedProvider("security")
    providers["fallback"] = _ScriptedProvider("fallback")

    for prompt, model in (
        ("AGENT ROLE: security", "security"),
        ("AGENT ROLE: performance", "fast"),
        ("plain review", "standard"),
    ):
        resp = router.generate_structured(
            system_prompt=prompt, user_payload="x", json_schema=FINDING_BATCH_SCHEMA, timeout_s=5
        )
        assert resp.tokens_in == 11 and resp.tokens_out == 4
        assert providers[model].calls == 1

    providers["deep"] = _ScriptedProvider("deep", [ModelTimeoutError("slow")])
    # Replace cached deep provider by using a fresh router for retry/backoff assertions.
    sleep_retry: list[float] = []
    retry_router = ModelRouter(
        _router_config(retry_attempts=2),
        provider_factory=lambda _p, _m: providers["deep"],
        sleep_fn=sleep_retry.append,
        jitter_fn=lambda _upper: 0.0,
    )
    retry_router.generate_structured(
        system_prompt="AGENT ROLE: bug_detection", user_payload="x", json_schema=FINDING_BATCH_SCHEMA, timeout_s=5
    )
    assert providers["deep"].calls == 2
    assert sleep_retry == [0.5]
    retry_stats = retry_router.stats_snapshot()
    assert retry_stats["totals"]["retries"] == 1
    assert retry_stats["totals"]["tokens_in"] == 11

    limited = _ScriptedProvider("deep", [ProviderRateLimitError("429", retry_after_s=2.0)])
    rate_sleeps: list[float] = []
    rate_router = ModelRouter(
        _router_config(retry_attempts=1),
        provider_factory=lambda _p, _m: limited,
        sleep_fn=rate_sleeps.append,
        jitter_fn=lambda _upper: 0.0,
    )
    rate_router.generate_structured(
        system_prompt="AGENT ROLE: bug_detection", user_payload="x", json_schema=FINDING_BATCH_SCHEMA, timeout_s=5
    )
    assert limited.calls == 2 and rate_sleeps == [2.0]

    deep_fail = _ScriptedProvider("deep", [ProviderAuthError("bad key")])
    fallback_ok = _ScriptedProvider("fallback")
    fallback_router = ModelRouter(
        _router_config(fallbacks=[ModelRouteTarget(provider="ollama", model="fallback")]),
        provider_factory=lambda _p, m: deep_fail if m == "deep" else fallback_ok,
        sleep_fn=lambda _s: None,
        jitter_fn=lambda _u: 0.0,
    )
    result = fallback_router.generate_structured(
        system_prompt="AGENT ROLE: bug_detection", user_payload="x", json_schema=FINDING_BATCH_SCHEMA, timeout_s=5
    )
    assert result.parsed_json == {"findings": []}
    assert deep_fail.calls == 1 and fallback_ok.calls == 1
    assert fallback_router.stats_snapshot()["totals"]["fallbacks"] == 1

    always_bad = ModelRouter(
        _router_config(retry_attempts=0),
        provider_factory=lambda _p, _m: _ScriptedProvider("x", [ModelUnavailableError("down")]),
        sleep_fn=lambda _s: None,
    )
    with pytest.raises(ModelUnavailableError):
        always_bad.generate_structured(
            system_prompt="x", user_payload="y", json_schema=FINDING_BATCH_SCHEMA, timeout_s=5
        )
    output_bad = ModelRouter(
        _router_config(retry_attempts=2),
        provider_factory=lambda _p, _m: _ScriptedProvider("x", [ModelOutputError("bad")]),
        sleep_fn=lambda _s: None,
    )
    with pytest.raises(ModelOutputError):
        output_bad.generate_structured(
            system_prompt="x", user_payload="y", json_schema=FINDING_BATCH_SCHEMA, timeout_s=5
        )
    assert output_bad.stats_snapshot()["totals"]["requests"] == 1


def test_provider_factory_config_routing_and_secret_safety(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    cfg = SentinelConfig(
        model_provider="router",
        model_routing=_router_config(fallbacks=[ModelRouteTarget(provider="ollama", model="fallback")]),
    )
    router = build_provider(cfg)
    assert isinstance(router, ModelRouter)
    resp = router.generate_structured(
        system_prompt="AGENT ROLE: security", user_payload="x", json_schema=FINDING_BATCH_SCHEMA, timeout_s=5
    )
    assert resp.parsed_json == {"findings": []}
    assert router.stats_snapshot()["routes"]

    env = {
        "PR_SENTINEL_MODEL_PROVIDER": "router",
        "PR_SENTINEL_OFFLINE": "true",
        "PR_SENTINEL_ROUTER_FAST": "mock:fast-m",
        "PR_SENTINEL_ROUTER_STANDARD": "mock:std-m",
        "PR_SENTINEL_ROUTER_DEEP": "mock:deep-m",
        "PR_SENTINEL_ROUTER_SECURITY": "mock:sec-m",
        "PR_SENTINEL_ROUTER_FALLBACKS": "mock:fallback-m",
        "PR_SENTINEL_ROUTER_RETRY_ATTEMPTS": "1",
        "PR_SENTINEL_ROUTER_BACKOFF_BASE_S": "0.1",
        "PR_SENTINEL_ANTHROPIC_API_KEY": "sk-ant-secret-value",
        "PR_SENTINEL_GEMINI_API_KEY": "gem-secret-value",
        "PR_SENTINEL_ANTHROPIC_BASE_URL": "https://api.anthropic.com",
    }
    loaded = load_config(env=env)
    assert loaded.model_routing.fast.model == "fast-m"
    assert loaded.model_routing.fallbacks[0].model == "fallback-m"
    assert loaded.provider_is_external_egress("router") is False
    summary = loaded.safe_summary()
    text = json.dumps(summary)
    assert "sk-ant-secret-value" not in text and "gem-secret-value" not in text
    assert summary["anthropic_api_key_set"] is True and summary["gemini_api_key_set"] is True

    with pytest.raises(ConfigError):
        load_config(env={"PR_SENTINEL_ROUTER_FAST": "missing-colon"})

    external_router = SentinelConfig(
        model_provider="router",
        offline=True,
        model_routing=_router_config(
            fast=ModelRouteTarget(provider="openai_compat", model="gpt"),
        ),
    )
    assert external_router.model_is_external_egress() is True
    built = build_provider(external_router)
    with pytest.raises(SecurityPolicyError):
        ReviewEngine(model_provider=built, offline=True).review(_diff())
    profile = tmp_path / "cfg.yml"
    profile.write_text("model_provider: router\nperformance:\n  max_concurrent_jobs: 3\n", encoding="utf-8")
    assert load_config(profile).performance.max_concurrent_jobs == 3


def test_anthropic_and_gemini_adapters_contracts() -> None:
    seen: list[httpx.Request] = []

    def anthropic_handler(req: httpx.Request) -> httpx.Response:
        seen.append(req)
        if req.url.path.endswith("/models"):
            return httpx.Response(200, json={"data": []})
        if req.url.path.endswith("/v1/messages"):
            body = json.loads(req.content)
            if body["model"] == "rate-limited":
                return httpx.Response(429, headers={"retry-after": "3"}, json={})
            return httpx.Response(
                200,
                json={
                    "content": [{"type": "tool_use", "name": "emit_structured_output", "input": {"findings": []}}],
                    "usage": {"input_tokens": 21, "output_tokens": 7},
                },
            )
        return httpx.Response(404)

    anth = AnthropicModelProvider(
        model_name="claude-test", api_key="sk-ant-test", transport=httpx.MockTransport(anthropic_handler)
    )
    assert anth.is_external_egress is True
    assert anth.healthcheck().available is True
    resp = anth.generate_structured(
        system_prompt="s", user_payload="u", json_schema=FINDING_BATCH_SCHEMA, timeout_s=5
    )
    assert resp.parsed_json == {"findings": []} and resp.tokens_in == 21 and resp.tokens_out == 7
    assert seen[0].headers["x-api-key"] == "sk-ant-test"
    assert seen[0].headers["anthropic-version"] == "2023-06-01"
    body = json.loads(seen[-1].content)
    assert body["tools"][0]["input_schema"] == FINDING_BATCH_SCHEMA
    assert body["tool_choice"]["name"] == "emit_structured_output"

    limited = AnthropicModelProvider(
        model_name="rate-limited", api_key="sk-ant-test", transport=httpx.MockTransport(anthropic_handler)
    )
    with pytest.raises(ProviderRateLimitError) as exc_info:
        limited.generate_structured(system_prompt="s", user_payload="u", json_schema=FINDING_BATCH_SCHEMA, timeout_s=5)
    assert exc_info.value.retry_after_s == 3.0
    with pytest.raises(ProviderAuthError):
        AnthropicModelProvider(model_name="x", api_key="").generate_structured(
            system_prompt="s", user_payload="u", json_schema=FINDING_BATCH_SCHEMA, timeout_s=5
        )

    def gemini_handler(req: httpx.Request) -> httpx.Response:
        if req.method == "GET":
            return httpx.Response(200, json={"name": "models/gemini-test"})
        body = json.loads(req.content)
        if "rate" in body["contents"][0]["parts"][0]["text"]:
            return httpx.Response(429, json={})
        return httpx.Response(
            200,
            json={
                "candidates": [{"content": {"parts": [{"text": json.dumps({"findings": []})}]}}],
                "usageMetadata": {"promptTokenCount": 31, "candidatesTokenCount": 9},
            },
        )

    gem = GeminiModelProvider(
        model_name="gemini-test", api_key="gem-secret", transport=httpx.MockTransport(gemini_handler)
    )
    assert gem.healthcheck().available is True
    gresp = gem.generate_structured(system_prompt="s", user_payload="u", json_schema=FINDING_BATCH_SCHEMA, timeout_s=5)
    assert gresp.parsed_json == {"findings": []} and gresp.tokens_in == 31 and gresp.tokens_out == 9
    with pytest.raises(ProviderRateLimitError):
        gem.generate_structured(
            system_prompt="s", user_payload="rate", json_schema=FINDING_BATCH_SCHEMA, timeout_s=5
        )
    with pytest.raises(ProviderAuthError):
        GeminiModelProvider(model_name="x", api_key="").generate_structured(
            system_prompt="s", user_payload="u", json_schema=FINDING_BATCH_SCHEMA, timeout_s=5
        )

    malformed = GeminiModelProvider(
        model_name="gemini-test",
        api_key="k",
        transport=httpx.MockTransport(lambda _r: httpx.Response(200, json={"candidates": []})),
    )
    with pytest.raises(ModelOutputError):
        malformed.generate_structured(
            system_prompt="s", user_payload="u", json_schema=FINDING_BATCH_SCHEMA, timeout_s=5
        )


def test_parallel_agent_execution_is_bounded_and_concurrent() -> None:
    lock = threading.Lock()
    state = {"active": 0, "max_active": 0}

    class ConcurrentProvider:
        provider_id = "concurrent"
        model_name = "concurrent-v1"
        max_context_tokens = 8_192
        is_external_egress = False

        def count_tokens(self, text: str) -> Any:
            from pr_sentinel.providers.llm.base import TokenCount

            return TokenCount(tokens=len(text.split()), estimated=True)

        def healthcheck(self) -> Any:
            from pr_sentinel.providers.llm.base import ProviderHealth

            return ProviderHealth(True, self.provider_id, self.model_name)

        def generate_structured(self, *, system_prompt: str, user_payload: str, json_schema: dict[str, Any], timeout_s: float) -> Any:
            del system_prompt, user_payload, json_schema, timeout_s
            from pr_sentinel.providers.llm.base import StructuredModelResponse

            with lock:
                state["active"] += 1
                state["max_active"] = max(state["max_active"], state["active"])
            time.sleep(0.15)
            with lock:
                state["active"] -= 1
            return StructuredModelResponse("{}", {"findings": []}, 10, 2, 150, tokens_estimated=True)

    result = ReviewEngine(
        model_provider=ConcurrentProvider(),
        intelligence=ReviewIntelligenceConfig(
            agents=["security", "bug_detection", "performance"],
            max_parallel_agents=3,
            fix_generation_enabled=False,
            memory_enabled=False,
        ),
        performance=PerformanceConfig(cache_enabled=False, parse_cache_enabled=False),
    ).review(_diff())
    assert result.status == "COMPLETED"
    assert state["max_active"] == 3
    assert result.metrics.inference_time_s > result.metrics.wall_time_s


def test_result_cache_parse_cache_correctness_and_invalidation(tmp_path: Path) -> None:
    store = SQLiteCheckpointStore(tmp_path / "cache.db")
    try:
        diff = _diff()
        first_provider = MockModelProvider()
        first = ReviewEngine(
            model_provider=first_provider,
            checkpoint_store=store,
            intelligence=ReviewIntelligenceConfig(fix_generation_enabled=False, memory_enabled=False),
        ).review(diff)
        assert first.status == "COMPLETED"
        assert first.metadata.get("cache_hit") is False
        assert first_provider.calls > 0

        second_provider = MockModelProvider()
        second = ReviewEngine(
            model_provider=second_provider,
            checkpoint_store=store,
            intelligence=ReviewIntelligenceConfig(fix_generation_enabled=False, memory_enabled=False),
        ).review(diff)
        assert second_provider.calls == 0
        assert second.metadata.get("cache_hit") is True
        assert second.run_id != first.run_id
        assert [f.finding_id for f in second.findings] == [f.finding_id for f in first.findings]
        assert store.get_result(second.run_id) is not None

        policy_provider = MockModelProvider()
        changed_policy = ReviewEngine(
            model_provider=policy_provider,
            policy=ReviewPolicyConfig(max_findings=50),
            checkpoint_store=store,
            intelligence=ReviewIntelligenceConfig(fix_generation_enabled=False, memory_enabled=False),
        ).review(diff)
        assert policy_provider.calls > 0
        assert changed_policy.metadata.get("cache_hit") is False

        other_provider = MockModelProvider()
        other_model = ReviewEngine(
            model_provider=other_provider,
            checkpoint_store=store,
            intelligence=ReviewIntelligenceConfig(
                fix_generation_enabled=False, memory_enabled=False, input_cost_per_1k_usd=2.0
            ),
        ).review(diff)
        assert other_provider.calls > 0
        assert other_model.metadata.get("cache_hit") is False

        # Expiry invalidates the cache entry.
        store._conn.execute("UPDATE review_result_cache SET expires_at='2000-01-01T00:00:00+00:00'")
        store._conn.commit()
        expired_provider = MockModelProvider()
        expired = ReviewEngine(
            model_provider=expired_provider,
            checkpoint_store=store,
            intelligence=ReviewIntelligenceConfig(fix_generation_enabled=False, memory_enabled=False),
        ).review(diff)
        assert expired.metadata.get("cache_hit") is False
        assert expired_provider.calls > 0

        # Clear invalidates all cached results.
        assert store.clear_review_cache() >= 1
        cleared_provider = MockModelProvider()
        cleared = ReviewEngine(
            model_provider=cleared_provider,
            checkpoint_store=store,
            intelligence=ReviewIntelligenceConfig(fix_generation_enabled=False, memory_enabled=False),
        ).review(diff)
        assert cleared.metadata.get("cache_hit") is False
        assert cleared_provider.calls > 0

        # Cache can be disabled.
        disabled_provider = MockModelProvider()
        disabled = ReviewEngine(
            model_provider=disabled_provider,
            checkpoint_store=store,
            performance=PerformanceConfig(cache_enabled=False),
            intelligence=ReviewIntelligenceConfig(fix_generation_enabled=False, memory_enabled=False),
        ).review(diff)
        assert disabled.metadata.get("cache_hit") is False
        assert disabled_provider.calls > 0

        # Parse cache reuses unchanged-file parse results when result caching is off.
        parse_engine = ReviewEngine(
            model_provider=MockModelProvider(),
            checkpoint_store=store,
            performance=PerformanceConfig(cache_enabled=False, parse_cache_enabled=True),
            intelligence=ReviewIntelligenceConfig(fix_generation_enabled=False, memory_enabled=False),
        )
        p1 = parse_engine.review(diff)
        p2 = parse_engine.review(diff)
        assert p1.metadata["parse_cache"]["misses"] >= 1
        assert p2.metadata["parse_cache"]["hits"] >= 1
    finally:
        store.close()


def test_bounded_ttl_cache_correctness_expiry_and_eviction() -> None:
    cache: BoundedTTLCache[str] = BoundedTTLCache(max_entries=2, ttl_s=0.05)
    cache.put("a", "1")
    cache.put("b", "2")
    assert cache.get("a") == "1"  # touch a so b is least recently used
    cache.put("c", "3")
    assert cache.get("b") is None
    assert cache.get("a") == "1" and cache.get("c") == "3"
    stats = cache.stats()
    assert stats["entries"] == 2 and stats["evictions"] == 1 and stats["hits"] >= 2
    time.sleep(0.07)
    assert cache.get("a") is None
    cache.clear()
    assert cache.stats()["entries"] == 0
    pcache = ParseResultCache(max_entries=4)
    first_key = pcache.key_for(_diff().files[0], ast_max_bytes=1000, parse_timeout_s=1.0)
    second_key = pcache.key_for(_diff("other/repo").files[0], ast_max_bytes=1000, parse_timeout_s=1.0)
    assert first_key == second_key
    assert pcache.key_for(_diff().files[0], ast_max_bytes=2000, parse_timeout_s=1.0) != first_key


def _base_result() -> ReviewResult:
    return ReviewEngine(
        model_provider=MockModelProvider(),
        intelligence=ReviewIntelligenceConfig(fix_generation_enabled=False, memory_enabled=False),
        performance=PerformanceConfig(cache_enabled=False),
    ).review(_diff())


def _with_finding(result: ReviewResult, severity: str, status: FindingStatus = FindingStatus.LIKELY) -> ReviewResult:
    base = result.findings[0]
    finding = ReviewFinding.model_validate(
        {
            **base.model_dump(mode="json"),
            "severity": severity,
            "status": status.value,
        }
    )
    return result.model_copy(update={"findings": [finding]})


def test_ci_status_mapping_separates_ai_review_from_ci_and_blocks_on_failures() -> None:
    base = _base_result()
    assert AI_REVIEW_CONTEXT == "pr-sentinel/ai-review"
    passed = map_review_to_ci_status(_base_result().model_copy(update={"findings": []}))
    assert passed.state == "success" and passed.quality_gate_passed is True
    assert passed.context == AI_REVIEW_CONTEXT

    critical = map_review_to_ci_status(_with_finding(base, "critical"))
    assert critical.state == "failure" and critical.blocking_findings == 1
    high = map_review_to_ci_status(_with_finding(base, "high"))
    assert high.state == "failure"
    permissive = map_review_to_ci_status(
        _with_finding(base, "high"), CIPolicyConfig(block_on_high=False, block_on_critical=True)
    )
    assert permissive.state == "success"
    medium = map_review_to_ci_status(_with_finding(base, "medium"))
    assert medium.state == "success"
    medium_block = map_review_to_ci_status(_with_finding(base, "medium"), CIPolicyConfig(block_on_medium=True))
    assert medium_block.state == "failure"
    false_positive = map_review_to_ci_status(_with_finding(base, "critical", FindingStatus.FALSE_POSITIVE))
    assert false_positive.state == "success"

    # Failed, cancelled, timed-out, or pending CI can never pass the AI review gate.
    for conclusion in ("failure", "cancelled", "timed_out", "action_required"):
        decision = map_review_to_ci_status(base.model_copy(update={"findings": []}), ci_conclusion=conclusion)
        assert decision.state == "failure" and decision.quality_gate_passed is False
    pending = map_review_to_ci_status(base.model_copy(update={"findings": []}), ci_conclusion="pending")
    assert pending.state == "pending" and pending.quality_gate_passed is False
    partial = map_review_to_ci_status(
        base.model_copy(update={"status": "PARTIAL", "partial": True, "findings": []})
    )
    assert partial.state == "failure"
    partial_allowed = map_review_to_ci_status(
        base.model_copy(update={"status": "PARTIAL", "partial": True, "findings": []}),
        CIPolicyConfig(block_on_partial=False),
    )
    assert partial_allowed.state == "neutral" and partial_allowed.quality_gate_passed is False

    seen: list[httpx.Request] = []

    def handler(req: httpx.Request) -> httpx.Response:
        seen.append(req)
        return httpx.Response(201, json={"id": 1})

    decision = CIStatusDecision(state="failure", description="blocking finding", context=AI_REVIEW_CONTEXT)
    out = publish_github_commit_status(
        api_url="https://api.github.com",
        token="tok",
        repo_ref="owner/repo",
        sha="b" * 40,
        decision=decision,
        target_url="https://example.com/report",
        transport=httpx.MockTransport(handler),
    )
    assert out["published"] is True and out["context"] == AI_REVIEW_CONTEXT
    assert seen[0].url.path == f"/repos/owner/repo/statuses/{'b' * 40}"
    body = json.loads(seen[0].content)
    assert body["context"] == AI_REVIEW_CONTEXT and body["state"] == "failure"
    with pytest.raises(ProviderAuthError):
        publish_github_commit_status(
            api_url="https://api.github.com", token="", repo_ref="owner/repo", sha="b" * 40, decision=decision
        )
    with pytest.raises(ProviderError):
        publish_github_commit_status(
            api_url="https://api.github.com",
            token="tok",
            repo_ref="owner/repo",
            sha="short",
            decision=decision,
        )


def test_workflows_are_valid_least_privilege_and_safe_for_forks() -> None:
    root = Path(__file__).resolve().parents[2]
    workflows = root / ".github" / "workflows"
    names = {"ci.yml", "cd.yml", "ai-review.yml"}
    for name in names:
        path = workflows / name
        assert path.is_file(), f"missing workflow {name}"
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
        assert isinstance(data, dict) and "jobs" in data
        # YAML 1.1 parses bare `on` as boolean; workflow files should quote it or we accept True.
        triggers = data.get("on", data.get(True))
        assert triggers, f"{name} has no trigger"

    ci_text = (workflows / "ci.yml").read_text(encoding="utf-8")
    for required in (
        "pull_request:",
        "workflow_dispatch:",
        "setup-python",
        "setup-node",
        "ruff check",
        "mypy",
        "pytest",
        "coverage report",
        "npm ci",
        "npm run build",
        "pip-audit",
        "gitleaks",
        "codeql",
        "docker build",
        "pr-sentinel doctor",
    ):
        assert required in ci_text, f"CI missing {required}"
    ci = yaml.safe_load(ci_text)
    assert ci["permissions"]["contents"] == "read"
    assert ci["jobs"]["python"]["strategy"]["matrix"]["python-version"] == ["3.11", "3.12"]

    review_text = (workflows / "ai-review.yml").read_text(encoding="utf-8")
    assert "pull_request_target" not in review_text
    assert "github.event.pull_request.base.sha" in review_text
    assert "persist-credentials: false" in review_text
    assert "--publish-status" in review_text
    assert "pr-sentinel/ai-review" not in review_text or "--publish-status" in review_text
    assert "secrets." in review_text and "head.repo.full_name == github.repository" in review_text
    review = yaml.safe_load(review_text)
    assert set(review["permissions"]) <= {"contents", "pull-requests", "statuses"}
    assert review["permissions"]["contents"] == "read"
    assert "issues" not in review["permissions"]

    cd_text = (workflows / "cd.yml").read_text(encoding="utf-8")
    cd = yaml.safe_load(cd_text)
    assert cd["jobs"]["deploy-production"]["environment"] == "production"
    assert "tags:" in cd_text and "v*" in cd_text
    assert "environment: production" in cd_text
    assert "environment: staging" in cd_text
    assert "packages: write" in cd_text
    assert cd["env"]["REGISTRY"] == "ghcr.io"
    build_steps = cd["jobs"]["build-and-publish"]["steps"]
    assert any("docker/build-push-action" in str(step.get("uses", "")) for step in build_steps)
    assert "release" in cd_text.lower()
