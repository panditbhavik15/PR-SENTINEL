"""Local Git repository and unified patch file adapter (zero network, safe argv)."""

from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path

from pr_sentinel.core.diff_normalizer import parse_unified_diff, sanitize_repo_path
from pr_sentinel.core.models import ChangeRequest, NormalizedDiff, RepositoryRef, ReviewResult
from pr_sentinel.errors import DiffParseError, ProviderError, SecurityPolicyError
from pr_sentinel.exporters.markdown import export_markdown
from pr_sentinel.providers.git.base import AdapterStatus, ChangedFileEntry, PublishResult, ReviewTarget

_SAFE_REF_RE = re.compile(r"^[A-Za-z0-9._/\-~^@{}]+$")
MAX_PATCH_BYTES = 50_000_000


def _validate_git_ref(ref: str) -> str:
    if not ref or ref.startswith("-") or not _SAFE_REF_RE.match(ref):
        raise SecurityPolicyError(f"unsafe or invalid git ref: {ref!r}")
    return ref


def run_safe_git(repo_dir: Path, args: list[str], *, timeout_s: float = 60.0) -> str:
    """Invoke git with shell=False, hooks disabled, ext-diff and textconv disabled."""
    env = dict(os.environ)
    env["GIT_TERMINAL_PROMPT"] = "0"
    env["GIT_CONFIG_NOSYSTEM"] = "1"
    argv = [
        "git",
        "-c",
        "core.fsmonitor=false",
        "-c",
        "core.hooksPath=",
        "-c",
        "diff.external=",
        "-C",
        str(repo_dir),
        *args,
    ]
    try:
        proc = subprocess.run(
            argv,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout_s,
            shell=False,
            env=env,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise ProviderError(f"git invocation failed: {exc}") from exc
    if proc.returncode != 0:
        raise ProviderError(f"git command failed ({proc.returncode}): {(proc.stderr or proc.stdout).strip()[:300]}")
    return proc.stdout


def load_safe_repo_file(repo_dir: Path, rel_path: str, *, max_bytes: int = 1_048_576) -> str | None:
    """Read a workspace file only if its resolved real path stays strictly inside repo_dir."""
    safe_rel = sanitize_repo_path(rel_path)
    if not safe_rel:
        return None
    root_real = repo_dir.resolve()
    candidate = (repo_dir / safe_rel)
    if candidate.is_symlink():
        target_real = candidate.resolve()
        if not target_real.is_relative_to(root_real):
            raise SecurityPolicyError(f"symlink escape blocked for path {rel_path!r}")
    try:
        real = candidate.resolve()
        if not real.is_relative_to(root_real) or not real.is_file():
            return None
        if real.stat().st_size > max_bytes:
            return None
        raw = real.read_bytes()
        if b"\x00" in raw:
            return None
        return raw.decode("utf-8", errors="replace")
    except OSError:
        return None


class LocalGitAdapter:
    """Reads diffs from a local git repository or standalone unified `.patch` file."""

    name = "local"
    integration_status: AdapterStatus = "LIVE-INTEGRATION-TESTED"

    def fetch_change_metadata(self, target: ReviewTarget) -> ChangeRequest:
        if target.patch_file is not None:
            return ChangeRequest(
                provider="local",
                repo=RepositoryRef(provider="local", repo_id=target.patch_file.stem, display_name=target.repo_ref),
                kind="local_diff",
                title=f"Patch file: {target.patch_file.name}",
                base_ref=target.base_ref,
                head_ref=target.head_ref,
                base_sha="patch-base",
                head_sha="patch-head",
            )
        repo_dir = (target.local_path or Path(".")).resolve()
        base_ref = _validate_git_ref(target.base_ref)
        head_ref = _validate_git_ref(target.head_ref)
        base_sha = run_safe_git(repo_dir, ["rev-parse", base_ref]).strip()
        head_sha = run_safe_git(repo_dir, ["rev-parse", head_ref]).strip()
        title = run_safe_git(repo_dir, ["log", "-1", "--pretty=%s", head_sha]).strip()
        return ChangeRequest(
            provider="local",
            repo=RepositoryRef(provider="local", repo_id=repo_dir.name, display_name=target.repo_ref or repo_dir.name),
            kind="local_diff",
            title=title[:180],
            base_ref=base_ref,
            head_ref=head_ref,
            base_sha=base_sha,
            head_sha=head_sha,
        )

    def list_changed_files(self, target: ReviewTarget) -> list[ChangedFileEntry]:
        diff = self.fetch_diff(target)
        return [
            ChangedFileEntry(
                file_path=f.file_path,
                old_path=f.old_path,
                change_type=f.change_type,
                lines_added=f.lines_added,
                lines_deleted=f.lines_deleted,
            )
            for f in diff.files
        ]

    def fetch_diff(self, target: ReviewTarget) -> NormalizedDiff:
        change = self.fetch_change_metadata(target)
        if target.patch_file is not None:
            if not target.patch_file.is_file():
                raise DiffParseError(f"patch file not found: {target.patch_file}")
            try:
                size = target.patch_file.stat().st_size
            except OSError as exc:
                raise DiffParseError(f"cannot inspect patch file: {exc}") from exc
            if size > MAX_PATCH_BYTES:
                raise DiffParseError(
                    f"patch file is {size} bytes; limit is {MAX_PATCH_BYTES} bytes"
                )
            try:
                raw_patch = target.patch_file.read_text(encoding="utf-8", errors="replace")
            except OSError as exc:
                raise DiffParseError(f"cannot read patch file: {exc}") from exc
            return parse_unified_diff(raw_patch, change, ingestion_mode="patch_file")

        repo_dir = (target.local_path or Path(".")).resolve()
        base_ref = _validate_git_ref(target.base_ref)
        head_ref = _validate_git_ref(target.head_ref)
        raw_diff = run_safe_git(
            repo_dir,
            ["diff", "--no-ext-diff", "--no-textconv", "--find-renames", f"{base_ref}..{head_ref}"],
        )
        normalized = parse_unified_diff(raw_diff, change, ingestion_mode="local_git")
        # Hydrate safe file contents from head workspace when available (read-only, symlink-guarded).
        for fdiff in normalized.files:
            if not fdiff.is_binary and fdiff.change_type != "deleted":
                content = load_safe_repo_file(repo_dir, fdiff.file_path)
                if content is not None:
                    fdiff.full_content = content
        return normalized

    def supports_clone_fallback(self) -> bool:
        return False

    def publish_review(
        self,
        target: ReviewTarget,
        result: ReviewResult,
        *,
        dry_run: bool = True,
    ) -> PublishResult:
        del target
        return PublishResult(
            published=False,
            dry_run=dry_run,
            provider=self.name,
            summary_markdown=export_markdown(result),
            warnings=[] if dry_run else ["local provider has no remote PR to publish comments to"],
        )
