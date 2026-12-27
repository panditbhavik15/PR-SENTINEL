"""Contract tests for Git providers (GitHub, GitLab, Bitbucket) and LLM providers (Ollama, OpenAI-compat, Mock)."""

from __future__ import annotations

import json

import httpx
import pytest

from pr_sentinel.core.diff_normalizer import parse_unified_diff
from pr_sentinel.core.engine import ReviewEngine
from pr_sentinel.core.models import ChangeRequest, RepositoryRef
from pr_sentinel.errors import (
    ModelOutputError,
    ModelTimeoutError,
    ModelUnavailableError,
    ProviderAuthError,
    ProviderLimitError,
    ProviderRateLimitError,
    SecurityPolicyError,
)
from pr_sentinel.providers.git.base import ReviewTarget
from pr_sentinel.providers.git.bitbucket import BitbucketAdapter
from pr_sentinel.providers.git.github import GitHubAdapter
from pr_sentinel.providers.git.gitlab import GitLabAdapter
from pr_sentinel.providers.llm.mock import MockModelProvider
from pr_sentinel.providers.llm.ollama import OllamaModelProvider
from pr_sentinel.providers.llm.openai_compat import OpenAICompatibleProvider
from pr_sentinel.providers.llm.prompts import FINDING_BATCH_SCHEMA

SAMPLE_DIFF = "diff --git a/a.py b/a.py\n--- /dev/null\n+++ b/a.py\n@@ -0,0 +1,2 @@\n+x = 1\n+y = 2\n"


def test_github_adapter_metadata_pagination_406_429_and_idempotent_publish() -> None:
    calls: list[tuple[str, str]] = []

    def handler(req: httpx.Request) -> httpx.Response:
        calls.append((req.method, req.url.path))
        if req.url.path.endswith("/pulls/42") and req.headers.get("accept") == "application/vnd.github.v3.diff":
            return httpx.Response(406, text="diff too large")
        if req.url.path.endswith("/pulls/42"):
            return httpx.Response(
                200,
                json={
                    "title": "Large refactor",
                    "body": "desc",
                    "user": {"login": "octo"},
                    "base": {"ref": "main", "sha": "a" * 40},
                    "head": {"ref": "feat", "sha": "b" * 40},
                    "html_url": "https://github.com/org/repo/pull/42",
                },
            )
        if req.url.path.endswith("/files"):
            page = int(req.url.params.get("page", "1"))
            if page == 1:
                return httpx.Response(200, json=[{"filename": "a.py", "status": "added", "additions": 2, "deletions": 0}])
            return httpx.Response(200, json=[])
        if req.url.path.endswith("/issues/42/comments") and req.method == "GET":
            return httpx.Response(
                200,
                json=[{"id": 99, "body": "<!-- pr-sentinel:run:org/repo:pr-42 -->\nold"}],
            )
        if req.url.path.endswith("/issues/comments/99") and req.method == "PATCH":
            return httpx.Response(200, json={"id": 99})
        return httpx.Response(429, text="rate limited")

    gh = GitHubAdapter(token="test", transport=httpx.MockTransport(handler))
    target = ReviewTarget(repo_ref="org/repo", pr_number=42)
    meta = gh.fetch_change_metadata(target)
    assert meta.number == 42 and meta.author == "octo"
    files = gh.list_changed_files(target)
    assert len(files) == 1 and files[0].file_path == "a.py"
    with pytest.raises(ProviderLimitError):
        gh.fetch_diff(target)

    # Publish idempotently updates comment 99 instead of creating a duplicate!
    diff = parse_unified_diff(SAMPLE_DIFF, meta)
    res = ReviewEngine(model_provider=MockModelProvider()).review(diff)
    dry = gh.publish_review(target, res, dry_run=True)
    assert dry.dry_run is True and dry.published is False
    pub = gh.publish_review(target, res, dry_run=False)
    assert pub.published is True and pub.comment_ids == ["99"]
    assert ("PATCH", "/repos/org/repo/issues/comments/99") in calls


def test_github_auth_and_rate_limit_errors() -> None:
    gh401 = GitHubAdapter(transport=httpx.MockTransport(lambda _r: httpx.Response(401)))
    with pytest.raises(ProviderAuthError):
        gh401.fetch_change_metadata(ReviewTarget(repo_ref="o/r", pr_number=1))
    gh429 = GitHubAdapter(transport=httpx.MockTransport(lambda _r: httpx.Response(429)))
    with pytest.raises(ProviderRateLimitError):
        gh429.fetch_change_metadata(ReviewTarget(repo_ref="o/r", pr_number=1))


def test_gitlab_adapter_normal_and_truncated_mr() -> None:
    def ok_handler(req: httpx.Request) -> httpx.Response:
        if req.url.path.endswith("/merge_requests/7"):
            return httpx.Response(
                200,
                json={
                    "title": "MR 7",
                    "target_branch": "main",
                    "source_branch": "feat",
                    "diff_refs": {"base_sha": "a" * 40, "head_sha": "b" * 40},
                    "author": {"username": "dev"},
                },
            )
        if req.url.path.endswith("/diffs"):
            return httpx.Response(
                200,
                json=[{"old_path": "a.py", "new_path": "a.py", "new_file": True, "diff": "@@ -0,0 +1,2 @@\n+x = 1\n+y = 2\n"}],
            )
        return httpx.Response(201, json={"id": 501})

    gl = GitLabAdapter(token="gl-tok", transport=httpx.MockTransport(ok_handler))
    target = ReviewTarget(repo_ref="group/repo", pr_number=7)
    diff = gl.fetch_diff(target)
    assert diff.change.kind == "merge_request"
    assert len(diff.files) == 1

    gl_trunc = GitLabAdapter(
        transport=httpx.MockTransport(
            lambda _r: httpx.Response(200, json=[{"old_path": "big.py", "new_path": "big.py", "too_large": True}])
        )
    )
    with pytest.raises(ProviderLimitError):
        gl_trunc.list_changed_files(target)


def test_bitbucket_adapter_enforces_cloud_8k_line_cap() -> None:
    def big_diffstat(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "values": [
                    {"new": {"path": "big.py"}, "old": None, "status": "added", "lines_added": 8184, "lines_removed": 0}
                ]
            },
        )

    bb = BitbucketAdapter(token="bb-tok", transport=httpx.MockTransport(big_diffstat))
    with pytest.raises(ProviderLimitError):
        bb.list_changed_files(ReviewTarget(repo_ref="ws/repo", pr_number=99))


def test_ollama_and_openai_compat_contracts_and_offline_guard() -> None:
    good = OllamaModelProvider(
        transport=httpx.MockTransport(
            lambda r: httpx.Response(
                200,
                json={"models": [{"name": "qwen2.5-coder:7b"}]}
                if r.url.path.endswith("/api/tags")
                else {"message": {"content": json.dumps({"findings": []})}, "prompt_eval_count": 50, "eval_count": 10},
            )
        )
    )
    assert good.is_external_egress is False
    assert good.healthcheck().available is True
    resp = good.generate_structured(
        system_prompt="s", user_payload="u", json_schema=FINDING_BATCH_SCHEMA, timeout_s=5
    )
    assert resp.parsed_json == {"findings": []} and resp.tokens_estimated is False

    bad_json = OllamaModelProvider(
        transport=httpx.MockTransport(lambda _r: httpx.Response(200, json={"message": {"content": "not json"}}))
    )
    with pytest.raises(ModelOutputError):
        bad_json.generate_structured(system_prompt="s", user_payload="u", json_schema=FINDING_BATCH_SCHEMA, timeout_s=5)

    def raise_timeout(_r: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timeout")

    timed_out = OllamaModelProvider(transport=httpx.MockTransport(raise_timeout))
    with pytest.raises(ModelTimeoutError):
        timed_out.generate_structured(system_prompt="s", user_payload="u", json_schema=FINDING_BATCH_SCHEMA, timeout_s=1)

    oai_down = OpenAICompatibleProvider(
        base_url="https://example.com/v1",
        model_name="m",
        api_key="dummy-key",
        transport=httpx.MockTransport(lambda _r: httpx.Response(503)),
    )
    assert oai_down.is_external_egress is True
    with pytest.raises(ModelUnavailableError):
        oai_down.generate_structured(system_prompt="s", user_payload="u", json_schema=FINDING_BATCH_SCHEMA, timeout_s=5)

    # Offline mode MUST fail closed before calling any external endpoint!
    diff = parse_unified_diff(
        SAMPLE_DIFF,
        ChangeRequest(provider="local", repo=RepositoryRef(provider="local", repo_id="r", display_name="r"), base_sha="a" * 40, head_sha="b" * 40),
    )
    with pytest.raises(SecurityPolicyError):
        ReviewEngine(model_provider=oai_down, offline=True).review(diff)
