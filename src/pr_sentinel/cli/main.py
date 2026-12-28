"""CLI entrypoint for PR Sentinel (`pr-sentinel`)."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from pr_sentinel.agents.consensus import finding_fingerprint
from pr_sentinel.agents.fixes import apply_fix_proposal
from pr_sentinel.agents.memory import record_accepted_fix_memory
from pr_sentinel.ci.status import map_review_to_ci_status, publish_github_commit_status
from pr_sentinel.config import SentinelConfig, load_config
from pr_sentinel.core.engine import ReviewEngine
from pr_sentinel.core.models import ReviewResult
from pr_sentinel.errors import ConfigError, SecurityPolicyError, SentinelError
from pr_sentinel.exporters.json_export import export_json
from pr_sentinel.exporters.markdown import export_markdown
from pr_sentinel.exporters.sarif import export_gitlab_code_climate, export_sarif
from pr_sentinel.logging_utils import configure_logging
from pr_sentinel.providers.git.base import GitProviderAdapter, ReviewTarget
from pr_sentinel.providers.git.bitbucket import BitbucketAdapter
from pr_sentinel.providers.git.github import GitHubAdapter
from pr_sentinel.providers.git.gitlab import GitLabAdapter
from pr_sentinel.providers.git.local import LocalGitAdapter
from pr_sentinel.providers.llm.base import ModelProvider
from pr_sentinel.providers.llm.factory import build_provider
from pr_sentinel.security.scanners import GitleaksAdapter, OpengrepAdapter, OsvScannerAdapter
from pr_sentinel.storage.sqlite_store import SQLiteCheckpointStore


def _select_model(cfg: SentinelConfig, provider_override: str | None, model_override: str | None) -> ModelProvider:
    return build_provider(cfg, provider_override, model_override)


def _select_git(cfg: SentinelConfig, provider: str) -> GitProviderAdapter:
    if provider == "local":
        return LocalGitAdapter()
    if provider == "github":
        return GitHubAdapter(
            api_url=cfg.github_api_url,
            token=cfg.github_token.get_secret_value(),
            allowed_hosts=cfg.allowed_hosts,
        )
    if provider == "gitlab":
        return GitLabAdapter(
            api_url=cfg.gitlab_api_url,
            token=cfg.gitlab_token.get_secret_value(),
            allowed_hosts=cfg.allowed_hosts,
        )
    if provider == "bitbucket":
        return BitbucketAdapter(
            api_url=cfg.bitbucket_api_url,
            token=cfg.bitbucket_token.get_secret_value(),
            allowed_hosts=cfg.allowed_hosts,
        )
    raise SentinelError(f"unsupported git provider: {provider!r}")


def _render_result(result: ReviewResult, fmt: str) -> str:
    if fmt == "json":
        return export_json(result)
    if fmt == "sarif":
        return export_sarif(result)
    if fmt == "codeclimate":
        return export_gitlab_code_climate(result)
    return export_markdown(result)


def _cmd_review(args: argparse.Namespace, cfg: SentinelConfig) -> int:
    model = _select_model(cfg, args.model_provider, args.model)
    if args.offline:
        cfg.offline = True
    if getattr(args, "no_multi_agent", False):
        cfg.intelligence.enabled = False
    if getattr(args, "no_fixes", False):
        cfg.intelligence.fix_generation_enabled = False
    if getattr(args, "no_memory", False):
        cfg.intelligence.memory_enabled = False
    if not args.scanners_only and cfg.offline and model.is_external_egress:
        print(
            f"ERROR: offline mode blocks external model endpoint for {model.provider_id!r}",
            file=sys.stderr,
        )
        return 1

    git_adapter = _select_git(cfg, args.provider)
    target = ReviewTarget(
        repo_ref=args.repo or (Path(args.patch).stem if args.patch else Path(args.repo_path).resolve().name),
        pr_number=args.pr,
        base_ref=args.base,
        head_ref=args.head,
        local_path=Path(args.repo_path).resolve() if args.provider == "local" and not args.patch else None,
        patch_file=Path(args.patch).resolve() if args.patch else None,
    )
    normalized = git_adapter.fetch_diff(target)
    store = SQLiteCheckpointStore(cfg.db_path)
    try:
        engine = ReviewEngine(
            model_provider=model,
            limits=cfg.limits,
            policy=cfg.policy,
            checkpoint_store=store,
            offline=cfg.offline,
            retention_days=cfg.retention_days,
            intelligence=cfg.intelligence,
            performance=cfg.performance,
        )
        result = engine.review(
            normalized,
            workspace=target.local_path,
            run_id=args.resume or None,
            resume=bool(args.resume),
            scanners_only=args.scanners_only,
        )
    finally:
        store.close()

    rendered = _render_result(result, args.format)
    if args.out:
        out_path = Path(args.out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(rendered, encoding="utf-8")
        print(f"Wrote {args.format} report to {out_path} (run_id={result.run_id}, status={result.status})")
    else:
        print(rendered)

    if args.publish:
        pub = git_adapter.publish_review(target, result, dry_run=bool(args.dry_run))
        if pub.dry_run:
            print("Dry-run: publish skipped; rerun with --publish without --dry-run to post.", file=sys.stderr)
        if pub.warnings:
            for w in pub.warnings:
                print(f"WARNING: {w}", file=sys.stderr)

    if getattr(args, "publish_status", False):
        if args.dry_run:
            print("Dry-run: AI review commit status skipped.", file=sys.stderr)
        elif args.provider != "github":
            print("WARNING: --publish-status is implemented for GitHub only.", file=sys.stderr)
        else:
            decision = map_review_to_ci_status(
                result, cfg.ci_policy, ci_conclusion=getattr(args, "ci_conclusion", "") or None
            )
            try:
                published = publish_github_commit_status(
                    api_url=cfg.github_api_url,
                    token=cfg.github_token.get_secret_value(),
                    repo_ref=args.repo or result.change.repo.repo_id,
                    sha=result.change.head_sha,
                    decision=decision,
                    allowed_hosts=cfg.allowed_hosts,
                )
                print(
                    f"Published {published['context']}={published['state']}: {decision.description}",
                    file=sys.stderr,
                )
            except SentinelError as exc:
                print(f"WARNING: could not publish commit status ({exc.code}): {exc}", file=sys.stderr)

    if result.partial and not args.allow_partial:
        return 2
    if args.fail_on:
        order = {"info": 1, "low": 2, "medium": 3, "high": 4, "critical": 5}
        thresh = order[args.fail_on]
        if any(order[f.severity] >= thresh for f in result.findings):
            return 3
    return 0


def _cmd_status(args: argparse.Namespace, cfg: SentinelConfig) -> int:
    store = SQLiteCheckpointStore(cfg.db_path)
    try:
        res = store.get_result(args.run_id)
    finally:
        store.close()
    if res is None:
        print(f"ERROR: run {args.run_id!r} not found", file=sys.stderr)
        return 1
    if args.json:
        print(json.dumps({"run_id": res.run_id, "status": res.status, "partial": res.partial, "completeness": res.completeness.model_dump(mode="json")}, indent=2))
    else:
        c = res.completeness
        print(f"Run {res.run_id}: status={res.status} partial={res.partial}")
        print(f"  total={c.total_files} REVIEWED={c.reviewed_files} EXCLUDED={c.excluded_files} FAILED={c.failed_files} PENDING={c.pending_files}")
        print(f"  accounted={c.accounted_pct}% processed={c.processed_pct}% reviewed_of_reviewable={c.reviewed_pct}%")
    return 0


def _cmd_explain_exclusions(args: argparse.Namespace, cfg: SentinelConfig) -> int:
    store = SQLiteCheckpointStore(cfg.db_path)
    try:
        res = store.get_result(args.run_id)
    finally:
        store.close()
    if res is None:
        print(f"ERROR: run {args.run_id!r} not found", file=sys.stderr)
        return 1
    items = [e for e in res.file_statuses if e.status.value in ("EXCLUDED", "FAILED", "PENDING")]
    if args.json:
        print(json.dumps([e.model_dump(mode="json") for e in items], indent=2))
    else:
        if not items:
            print("All changed files were REVIEWED (0 excluded/failed/pending).")
        for e in items:
            print(f"[{e.status.value}] {e.file_path} ({e.reason_code or 'pending'}): {e.reason_detail or ''}")
    return 0


def _cmd_export(args: argparse.Namespace, cfg: SentinelConfig) -> int:
    store = SQLiteCheckpointStore(cfg.db_path)
    try:
        res = store.get_result(args.run_id)
    finally:
        store.close()
    if res is None:
        print(f"ERROR: run {args.run_id!r} not found", file=sys.stderr)
        return 1
    text = _render_result(res, args.format)
    if args.out:
        out_path = Path(args.out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(text, encoding="utf-8")
        print(f"Exported {args.format} to {out_path}")
    else:
        print(text)
    return 0


def _cmd_db_purge(args: argparse.Namespace, cfg: SentinelConfig) -> int:
    if not args.yes:
        print("Refusing to purge without --yes confirmation.", file=sys.stderr)
        return 1
    store = SQLiteCheckpointStore(cfg.db_path)
    try:
        if args.run_id:
            deleted = 1 if store.delete_run(args.run_id) else 0
        else:
            deleted = store.purge_older_than(args.older_than)
    finally:
        store.close()
    print(f"Purged {deleted} run(s).")
    return 0


def _cmd_doctor(args: argparse.Namespace, cfg: SentinelConfig) -> int:
    from pr_sentinel.intelligence.parser import _TS_AVAILABLE

    model = _select_model(cfg, args.model_provider, args.model)
    scanners = [GitleaksAdapter().detect(), OsvScannerAdapter().detect(), OpengrepAdapter().detect()]
    if cfg.offline and model.is_external_egress:
        model_health: dict[str, Any] = {
            "available": False,
            "provider_id": model.provider_id,
            "model_name": model.model_name,
            "detail": "blocked by offline policy",
        }
    else:
        model_health = model.healthcheck().__dict__
    report: dict[str, Any] = {
        "python": sys.version.split()[0],
        "tree_sitter_available": _TS_AVAILABLE,
        "db_path": str(cfg.db_path),
        "model": model_health,
        "scanners": [s.__dict__ for s in scanners],
        "git_providers": {
            "local": "LIVE-INTEGRATION-TESTED",
            "github": "MOCK-TESTED",
            "gitlab": "MOCK-TESTED",
            "bitbucket": "MOCK-TESTED",
        },
    }
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        print(f"Python: {report['python']} | Tree-sitter: {report['tree_sitter_available']}")
        mh = report["model"]
        print(f"Model ({mh['provider_id']} / {mh['model_name']}): available={mh['available']} — {mh['detail']}")
        for sc in report["scanners"]:
            print(f"Scanner {sc['tool_name']}: installed={sc['installed']} version={sc['version']} ({sc['license_note']})")
    return 0


def _cmd_bench(args: argparse.Namespace, cfg: SentinelConfig) -> int:
    from benchmarks.runner import run_benchmark_suite

    try:
        tiers = [int(t.strip()) for t in args.tiers.split(",") if t.strip()]
    except ValueError as exc:
        raise ConfigError(f"invalid --tiers value {args.tiers!r}: expected comma-separated integers") from exc
    if not tiers or any(t <= 0 or t > 1_000_000 for t in tiers):
        raise ConfigError("--tiers values must be between 1 and 1000000")
    out_dir = Path(args.out)
    run_benchmark_suite(
        tiers=tiers,
        out_dir=out_dir,
        model_provider_name=args.model_provider or "mock",
        model_name=args.model,
        cfg=cfg,
    )
    return 0


def _cmd_fix_apply(args: argparse.Namespace, cfg: SentinelConfig) -> int:
    if not args.approve:
        print("Refusing to apply a fix without --approve (explicit human approval).", file=sys.stderr)
        return 1
    store = SQLiteCheckpointStore(cfg.db_path)
    try:
        result = store.get_result(args.run_id)
        if result is None:
            print(f"ERROR: run {args.run_id!r} not found", file=sys.stderr)
            return 1
        index = next((i for i, p in enumerate(result.fix_proposals) if p.proposal_id == args.proposal_id), None)
        if index is None:
            print(f"ERROR: fix proposal {args.proposal_id!r} not found", file=sys.stderr)
            return 1
        workspace = Path(args.repo_path).resolve()
        try:
            applied = apply_fix_proposal(
                result.fix_proposals[index],
                workspace=workspace,
                approved=True,
                approved_by=args.approved_by or "human",
            )
        except SecurityPolicyError as exc:
            print(f"ERROR: {exc}", file=sys.stderr)
            return 1
        proposals = list(result.fix_proposals)
        proposals[index] = applied
        updated = result.model_copy(update={"fix_proposals": proposals})
        store.save_final_result(updated)
        if cfg.intelligence.memory_enabled:
            finding = next((f for f in result.findings if f.finding_id == applied.finding_id), None)
            repo_key = store.get_run_memory_key(args.run_id)
            if finding is not None and repo_key:
                record_accepted_fix_memory(
                    store,
                    repo_key,
                    finding_id=finding.finding_id,
                    file_path=finding.file_path,
                    title=finding.title,
                    summary=applied.explanation or finding.suggested_remediation,
                    fingerprint=finding_fingerprint(finding),
                    source_run_id=args.run_id,
                    evidence_snippet=finding.evidence_snippet,
                    ttl_days=cfg.intelligence.memory_ttl_days,
                )
    finally:
        store.close()
    print(f"Applied fix {applied.proposal_id} to {applied.file_path} (status={applied.status}).")
    return 0


def _cmd_memory(args: argparse.Namespace, cfg: SentinelConfig) -> int:
    store = SQLiteCheckpointStore(cfg.db_path)
    try:
        if args.memory_command == "list":
            entries = store.list_memory(args.repo_key, kind=args.kind or None, limit=args.limit)
            if args.json:
                print(json.dumps([e.model_dump(mode="json") for e in entries], indent=2))
            else:
                print(f"Memory for {args.repo_key}: {len(entries)} record(s)")
                for entry in entries:
                    print(f"  [{entry.kind}] {entry.memory_id} {entry.title} ({entry.summary[:80]})")
            return 0
        if args.memory_command == "delete":
            if not args.yes:
                print("Refusing to delete memory without --yes confirmation.", file=sys.stderr)
                return 1
            if args.memory_id:
                deleted = 1 if store.delete_memory(args.repo_key, args.memory_id) else 0
            else:
                deleted = store.delete_repo_memory(args.repo_key)
            print(f"Deleted {deleted} memory record(s) for {args.repo_key}.")
            return 0
        if args.memory_command == "convention":
            text = " ".join(args.conventions).strip()
            if not text or len(text) > 4_000:
                print("ERROR: conventions must be 1..4000 characters", file=sys.stderr)
                return 1
            memory_id = store.record_memory(
                args.repo_key,
                "convention",
                title="Repository conventions",
                summary=text,
                ttl_days=cfg.intelligence.memory_ttl_days,
            )
            print(f"Saved convention {memory_id} for {args.repo_key}.")
            return 0
    finally:
        store.close()
    return 1


def _cmd_serve(args: argparse.Namespace, cfg: SentinelConfig) -> int:
    import uvicorn

    from pr_sentinel.server.app import create_app

    app = create_app(cfg)
    uvicorn.run(app, host=args.host or cfg.server_host, port=args.port or cfg.server_port)
    return 0


def _cmd_autofix(args: argparse.Namespace, cfg: SentinelConfig) -> int:
    from pr_sentinel.autofix.engine import AutoFixEngine

    store = SQLiteCheckpointStore(cfg.db_path)
    try:
        model = _select_model(cfg, getattr(args, "model_provider", None), getattr(args, "model", None))
        engine = AutoFixEngine(
            model_provider=model,
            store=store,
            config=cfg.autofix,
            offline=cfg.offline,
            provider_timeout_s=cfg.limits.provider_timeout_s,
            max_retries=cfg.limits.max_retries,
        )
        act = args.autofix_command
        if act == "list":
            items = store.list_fix_proposals(run_id=args.run_id or None, status=args.status or None)
            print(json.dumps([p.model_dump(mode="json") for p in items], indent=2))
            return 0
        if act == "metrics":
            print(json.dumps(engine.metrics(run_id=args.run_id or None).model_dump(mode="json"), indent=2))
            return 0
        if act == "preview":
            print(json.dumps(engine.preview_fix(args.fix_id), indent=2))
            return 0
        if act == "generate":
            res = store.get_result(args.run_id)
            if res is None:
                print(f"ERROR: run {args.run_id!r} not found", file=sys.stderr)
                return 1
            findings = [f for f in res.findings if not args.finding_id or f.finding_id == args.finding_id]
            ws = Path(args.repo_path).resolve()
            props, errs = engine.generate_fixes_concurrent(args.run_id, findings, ws)
            print(json.dumps({"fixes": [p.model_dump(mode="json") for p in props], "errors": errs}, indent=2))
            return 0 if props or not errs else 1
        if act == "validate":
            prop = engine.validate_fix(args.fix_id, Path(args.repo_path).resolve())
            print(json.dumps(prop.model_dump(mode="json"), indent=2))
            return 0 if prop.status.value == "VALIDATED" else 2
        if act == "apply":
            prop = engine.apply_fix(args.fix_id, Path(args.repo_path).resolve(), approved=args.yes)
            print(json.dumps(prop.model_dump(mode="json"), indent=2))
            return 0
        if act == "reject":
            prop = engine.reject_fix(args.fix_id, reason=args.reason)
            print(json.dumps(prop.model_dump(mode="json"), indent=2))
            return 0
        return 1
    finally:
        store.close()


def _cmd_autonomous(args: argparse.Namespace, cfg: SentinelConfig) -> int:
    import uuid

    from pr_sentinel.autonomous.agents import CoordinatorAgent
    from pr_sentinel.autonomous.indexer import RepositoryIntelligenceEngine
    from pr_sentinel.autonomous.models import RepoEvent, RepoEventType

    store = SQLiteCheckpointStore(cfg.db_path)
    try:
        act = args.autonomous_command
        if act == "index":
            idx = RepositoryIntelligenceEngine(
                store,
                max_files=cfg.autonomous.max_index_files,
                max_file_bytes=cfg.autonomous.max_index_file_bytes,
            )
            ws = Path(args.repo_path).resolve()
            snap = idx.index_repository(args.repo_id or ws.name, ws)
            print(json.dumps(snap.model_dump(mode="json"), indent=2))
            return 0
        if act == "search":
            idx = RepositoryIntelligenceEngine(store)
            hits = idx.search(args.repo_id, args.query, top_k=args.top_k)
            print(json.dumps([h.model_dump(mode="json") for h in hits], indent=2))
            return 0
        if act == "metrics":
            print(json.dumps(store.get_autonomous_metrics(repo_id=args.repo_id or None).model_dump(mode="json"), indent=2))
            return 0
        if act == "events":
            print(json.dumps(store.list_autonomous_events(repo_id=args.repo_id or None, limit=args.limit), indent=2))
            return 0
        if act == "recommendations":
            recs = store.list_recommendations(repo_id=args.repo_id or None, severity=args.severity or None)
            print(json.dumps([r.model_dump(mode="json") for r in recs], indent=2))
            return 0
        if act == "workflows":
            wfs = store.list_agent_runs(repo_id=args.repo_id or None)
            print(json.dumps([w.model_dump(mode="json") for w in wfs], indent=2))
            return 0
        if act == "run":
            adapter = LocalGitAdapter()
            if args.patch:
                target = ReviewTarget(repo_ref=args.repo_id or Path(args.patch).stem, patch_file=Path(args.patch).resolve())
                ws = None
                repo_id = args.repo_id or Path(args.patch).stem
            else:
                ws = Path(args.repo_path).resolve()
                repo_id = args.repo_id or ws.name
                target = ReviewTarget(repo_ref=repo_id, local_path=ws, base_ref=args.base, head_ref=args.head)
            diff = adapter.fetch_diff(target)
            event = RepoEvent(
                event_id="cli-" + uuid.uuid4().hex[:12],
                provider="local",
                repo_id=repo_id,
                event_type=RepoEventType.MANUAL_SCAN,
                base_ref=args.base,
                head_ref=args.head,
                before_sha=diff.change.base_sha,
                after_sha=diff.change.head_sha,
                summary=f"CLI autonomous scan on {repo_id}",
            )
            store.save_autonomous_event(event, status="PROCESSED")
            model = _select_model(cfg, args.model_provider, args.model)
            coord = CoordinatorAgent(
                store=store,
                fast_provider=model,
                reasoning_provider=model,
                autonomous_config=cfg.autonomous,
                limits=cfg.limits,
                policy=cfg.policy,
                autofix_config=cfg.autofix,
                offline=cfg.offline,
            )
            res = coord.execute_workflow(
                event=event,
                diff=diff,
                workspace=ws,
                generate_fixes=not args.no_fixes,
                run_regression_tests=args.run_tests,
            )
            rendered = res.model_dump_json(indent=2)
            if args.out:
                out_p = Path(args.out)
                out_p.parent.mkdir(parents=True, exist_ok=True)
                out_p.write_text(rendered, encoding="utf-8")
                print(f"Wrote autonomous workflow report to {out_p} (workflow_id={res.workflow_id}, status={res.status})")
            else:
                print(rendered)
            return 0 if res.status in ("COMPLETED", "PARTIAL") else 2
        return 1
    finally:
        store.close()


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="pr-sentinel", description="PR Sentinel AI Code Review CLI")
    parser.add_argument("--config", type=Path, default=None, help="Optional YAML configuration file")
    sub = parser.add_subparsers(dest="command", required=True)

    p_rev = sub.add_parser("review", help="Run the 18-step PR Sentinel review pipeline")
    p_rev.add_argument("--provider", choices=("local", "github", "gitlab", "bitbucket"), default="local")
    p_rev.add_argument("--repo", default="", help="Repo reference (owner/repo for remote providers)")
    p_rev.add_argument("--repo-path", default=".", help="Local git repo directory")
    p_rev.add_argument("--patch", default="", help="Standalone unified .patch file path")
    p_rev.add_argument("--pr", type=int, default=None, help="PR / MR number")
    p_rev.add_argument("--base", default="main", help="Base git ref")
    p_rev.add_argument("--head", default="HEAD", help="Head git ref")
    p_rev.add_argument(
        "--model-provider",
        choices=("mock", "ollama", "openai_compat", "anthropic", "gemini", "router"),
        default=None,
    )
    p_rev.add_argument("--model", default=None)
    p_rev.add_argument("--format", choices=("markdown", "json", "sarif", "codeclimate"), default="markdown")
    p_rev.add_argument("--out", default="", help="Output file path")
    p_rev.add_argument("--scanners-only", action="store_true")
    p_rev.add_argument("--offline", action="store_true")
    p_rev.add_argument("--resume", default="", help="Resume an existing run_id")
    p_rev.add_argument("--allow-partial", action="store_true")
    p_rev.add_argument(
        "--dry-run",
        action="store_true",
        default=False,
        help="Preview publish output without posting comments (use with --publish)",
    )
    p_rev.add_argument("--publish", action="store_true", help="Explicitly post summary comment to remote provider")
    p_rev.add_argument(
        "--publish-status",
        action="store_true",
        help="Post separate pr-sentinel/ai-review commit status (GitHub only)",
    )
    p_rev.add_argument(
        "--ci-conclusion",
        choices=("success", "failure", "cancelled", "timed_out", "pending", "skipped"),
        default="",
        help="Known CI conclusion; failed or pending CI can never pass the AI review gate",
    )
    p_rev.add_argument("--fail-on", choices=("info", "low", "medium", "high", "critical"), default=None)
    p_rev.add_argument("--no-multi-agent", action="store_true", help="Use single-provider review instead of specialized agents")
    p_rev.add_argument("--no-fixes", action="store_true", help="Disable safe AI fix proposal generation")
    p_rev.add_argument("--no-memory", action="store_true", help="Disable repository review memory")

    p_st = sub.add_parser("status", help="Show completeness status for a stored run")
    p_st.add_argument("run_id")
    p_st.add_argument("--json", action="store_true")

    p_ex = sub.add_parser("explain-exclusions", help="List excluded/failed/pending files and reasons")
    p_ex.add_argument("run_id")
    p_ex.add_argument("--json", action="store_true")

    p_exp = sub.add_parser("export", help="Re-export a stored run")
    p_exp.add_argument("run_id")
    p_exp.add_argument("--format", choices=("markdown", "json", "sarif", "codeclimate"), default="json")
    p_exp.add_argument("--out", default="")

    p_db = sub.add_parser("db", help="Database maintenance commands")
    db_sub = p_db.add_subparsers(dest="db_command", required=True)
    p_purge = db_sub.add_parser("purge", help="Delete stored runs for retention/privacy")
    p_purge.add_argument("--older-than", type=int, default=30)
    p_purge.add_argument("--run-id", default="")
    p_purge.add_argument("--yes", action="store_true")

    p_doc = sub.add_parser("doctor", help="Check runtime, AST grammars, model provider, and scanners")
    p_doc.add_argument(
        "--model-provider",
        choices=("mock", "ollama", "openai_compat", "anthropic", "gemini", "router"),
        default=None,
    )
    p_doc.add_argument("--model", default=None)
    p_doc.add_argument("--json", action="store_true")

    p_bench = sub.add_parser("bench", help="Run tiered reproducible benchmarks")
    p_bench.add_argument("--tiers", default="500,2500,8000,20000")
    p_bench.add_argument(
        "--model-provider",
        choices=("mock", "ollama", "openai_compat", "anthropic", "gemini", "router"),
        default="mock",
    )
    p_bench.add_argument("--model", default=None)
    p_bench.add_argument("--out", default="benchmarks/runs")

    p_fix = sub.add_parser("fix", help="Review and apply safe fix proposals")
    fix_sub = p_fix.add_subparsers(dest="fix_command", required=True)
    p_fix_apply = fix_sub.add_parser("apply", help="Apply a validated fix proposal after explicit human approval")
    p_fix_apply.add_argument("run_id")
    p_fix_apply.add_argument("proposal_id")
    p_fix_apply.add_argument("--repo-path", default=".", help="Workspace directory for the fix")
    p_fix_apply.add_argument("--approve", action="store_true", help="Explicit human approval to modify workspace files")
    p_fix_apply.add_argument("--approved-by", default="human")

    p_mem = sub.add_parser("memory", help="Inspect or delete repository-scoped review memory")
    mem_sub = p_mem.add_subparsers(dest="memory_command", required=True)
    p_mem_list = mem_sub.add_parser("list", help="List non-expired memory for one repository")
    p_mem_list.add_argument("repo_key")
    p_mem_list.add_argument("--kind", default="")
    p_mem_list.add_argument("--limit", type=int, default=100)
    p_mem_list.add_argument("--json", action="store_true")
    p_mem_del = mem_sub.add_parser("delete", help="Delete memory for one repository")
    p_mem_del.add_argument("repo_key")
    p_mem_del.add_argument("--memory-id", default="")
    p_mem_del.add_argument("--yes", action="store_true")
    p_mem_conv = mem_sub.add_parser("convention", help="Save repository coding conventions")
    p_mem_conv.add_argument("repo_key")
    p_mem_conv.add_argument("conventions", nargs="+")

    p_srv = sub.add_parser("serve", help="Start local FastAPI server and Web UI")
    p_srv.add_argument("--host", default=None)
    p_srv.add_argument("--port", type=int, default=None)

    p_af = sub.add_parser("autofix", help="Intelligent Auto-Fix Engine commands")
    af_sub = p_af.add_subparsers(dest="autofix_command", required=True)
    p_af_gen = af_sub.add_parser("generate", help="Generate fix proposals for a review run")
    p_af_gen.add_argument("run_id")
    p_af_gen.add_argument("--finding-id", default="")
    p_af_gen.add_argument("--repo-path", default=".")
    p_af_gen.add_argument("--model-provider", choices=("mock", "ollama", "openai_compat"), default=None)
    p_af_gen.add_argument("--model", default=None)
    p_af_val = af_sub.add_parser("validate", help="Validate a fix proposal in an isolated sandbox")
    p_af_val.add_argument("fix_id")
    p_af_val.add_argument("--repo-path", default=".")
    p_af_pre = af_sub.add_parser("preview", help="Preview side-by-side diff and audit trail")
    p_af_pre.add_argument("fix_id")
    p_af_app = af_sub.add_parser("apply", help="Apply a validated fix (requires --yes; never commits/pushes)")
    p_af_app.add_argument("fix_id")
    p_af_app.add_argument("--repo-path", default=".")
    p_af_app.add_argument("--yes", action="store_true")
    p_af_rej = af_sub.add_parser("reject", help="Reject a fix proposal")
    p_af_rej.add_argument("fix_id")
    p_af_rej.add_argument("--reason", default="")
    p_af_lst = af_sub.add_parser("list", help="List fix proposals")
    p_af_lst.add_argument("--run-id", default="")
    p_af_lst.add_argument("--status", default="")
    p_af_met = af_sub.add_parser("metrics", help="Show auto-fix KPI metrics")
    p_af_met.add_argument("--run-id", default="")

    p_au = sub.add_parser("autonomous", help="Phase 5 Autonomous Repository Intelligence commands")
    au_sub = p_au.add_subparsers(dest="autonomous_command", required=True)
    p_au_idx = au_sub.add_parser("index", help="Incrementally index a local repository")
    p_au_idx.add_argument("--repo-path", default=".")
    p_au_idx.add_argument("--repo-id", default="")
    p_au_srch = au_sub.add_parser("search", help="Hybrid semantic code search over indexed repo")
    p_au_srch.add_argument("--repo-id", required=True)
    p_au_srch.add_argument("--query", required=True)
    p_au_srch.add_argument("--top-k", type=int, default=8)
    p_au_run = au_sub.add_parser("run", help="Run the multi-agent autonomous workflow")
    p_au_run.add_argument("--repo-path", default=".")
    p_au_run.add_argument("--repo-id", default="")
    p_au_run.add_argument("--patch", default="")
    p_au_run.add_argument("--base", default="main")
    p_au_run.add_argument("--head", default="HEAD")
    p_au_run.add_argument("--model-provider", choices=("mock", "ollama", "openai_compat"), default=None)
    p_au_run.add_argument("--model", default=None)
    p_au_run.add_argument("--no-fixes", action="store_true")
    p_au_run.add_argument("--run-tests", action="store_true")
    p_au_run.add_argument("--out", default="")
    p_au_met = au_sub.add_parser("metrics", help="Show autonomous agent metrics")
    p_au_met.add_argument("--repo-id", default="")
    p_au_ev = au_sub.add_parser("events", help="List autonomous webhook/scan events")
    p_au_ev.add_argument("--repo-id", default="")
    p_au_ev.add_argument("--limit", type=int, default=50)
    p_au_rec = au_sub.add_parser("recommendations", help="List autonomous recommendations")
    p_au_rec.add_argument("--repo-id", default="")
    p_au_rec.add_argument("--severity", default="")
    p_au_wf = au_sub.add_parser("workflows", help="List autonomous workflow runs")
    p_au_wf.add_argument("--repo-id", default="")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        cfg = load_config(args.config)
        configure_logging(cfg.log_level)
        if args.command == "review":
            return _cmd_review(args, cfg)
        if args.command == "status":
            return _cmd_status(args, cfg)
        if args.command == "explain-exclusions":
            return _cmd_explain_exclusions(args, cfg)
        if args.command == "export":
            return _cmd_export(args, cfg)
        if args.command == "db" and args.db_command == "purge":
            return _cmd_db_purge(args, cfg)
        if args.command == "doctor":
            return _cmd_doctor(args, cfg)
        if args.command == "bench":
            return _cmd_bench(args, cfg)
        if args.command == "fix" and args.fix_command == "apply":
            return _cmd_fix_apply(args, cfg)
        if args.command == "memory":
            return _cmd_memory(args, cfg)
        if args.command == "serve":
            return _cmd_serve(args, cfg)
        if args.command == "autofix":
            return _cmd_autofix(args, cfg)
        if args.command == "autonomous":
            return _cmd_autonomous(args, cfg)
        parser.error(f"unknown command: {args.command}")
        return 1
    except SentinelError as exc:
        print(f"ERROR [{exc.code}]: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
