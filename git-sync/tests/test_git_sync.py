"""Tests for git_sync.py using real temporary git repositories (no network)."""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import git_sync as gs  # noqa: E402


def run(repo: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", *args], cwd=str(repo), check=True, capture_output=True, text=True)


def commit(repo: Path, message: str, filename: str = "file.txt", content: str = "hello") -> None:
    (repo / filename).write_text(content, encoding="utf-8")
    run(repo, "add", ".")
    run(repo, "-c", "user.email=test@example.com", "-c", "user.name=Test", "commit", "-m", message)


@pytest.fixture
def project(tmp_path):
    remote = tmp_path / "remote.git"
    run(tmp_path, "init", "--bare", "-b", "main", str(remote))

    seed = tmp_path / "seed"
    seed.mkdir()
    run(seed, "init", "-b", "main")
    commit(seed, "initial")
    run(seed, "remote", "add", "origin", str(remote))
    run(seed, "push", "origin", "main")
    run(seed, "checkout", "-b", "develop")
    run(seed, "push", "origin", "develop")
    run(seed, "checkout", "main")

    root = tmp_path / "projects"
    root.mkdir()
    repo = root / "repo1"
    run(tmp_path, "clone", "--quiet", str(remote), str(repo))

    return {"remote": remote, "seed": seed, "root": root, "repo": repo}


def options(project, branches, **overrides) -> gs.SyncOptions:
    return gs.SyncOptions(root=project["root"], branches=branches, **overrides)


# ── discovery ────────────────────────────────────────────────────────────────

def test_discover_finds_repo_and_stops_at_git_folder(project):
    nested = project["repo"] / "vendor" / "nested-repo"
    nested.mkdir(parents=True)
    run(nested, "init")

    found = gs.discover_repos(project["root"], max_depth=4)

    assert found == [project["repo"]]  # nested repo under repo1 is not descended into


def test_discover_respects_excludes(project):
    other = project["root"] / "node_modules" / "pkg"
    other.mkdir(parents=True)
    run(other, "init")

    found = gs.discover_repos(project["root"], max_depth=4, excludes=("**/node_modules/**",))

    assert other not in found
    assert project["repo"] in found


# ── fetch-only branches ──────────────────────────────────────────────────────

def test_fetch_only_updates_remote_tracking_without_local_branch(project):
    run(project["seed"], "checkout", "develop")
    commit(project["seed"], "second on develop", filename="d.txt")
    run(project["seed"], "push", "origin", "develop")

    result = gs.sync_repo(project["repo"], options(project, (gs.BranchConfig("develop", sync=False),)))

    assert result.ok
    assert result.branches[0].status == "updated"
    assert gs.rev_parse(project["repo"], "refs/heads/develop") is None  # local branch never created
    assert gs.rev_parse(project["repo"], "refs/remotes/origin/develop") == gs.rev_parse(project["seed"], "develop")


def test_branch_not_found_on_remote(project):
    result = gs.sync_repo(project["repo"], options(project, (gs.BranchConfig("no-such-branch"),)))

    assert result.ok
    assert result.branches[0].status == "not_found"


# ── sync branches ────────────────────────────────────────────────────────────

def test_sync_fast_forwards_local_branch_when_not_checked_out(project):
    # "main" (not "develop") is checked out in repo1, so develop can be fast-forwarded in place.
    run(project["seed"], "checkout", "develop")
    commit(project["seed"], "second on develop", filename="d.txt")
    run(project["seed"], "push", "origin", "develop")

    result = gs.sync_repo(project["repo"], options(project, (gs.BranchConfig("develop", sync=True),)))

    assert result.branches[0].status == "synced"
    assert gs.rev_parse(project["repo"], "refs/heads/develop") == gs.rev_parse(project["seed"], "develop")


def test_sync_merges_checked_out_branch_cleanly(project):
    commit(project["seed"], "second on main", filename="m.txt")
    run(project["seed"], "push", "origin", "main")

    result = gs.sync_repo(project["repo"], options(project, (gs.BranchConfig("main", sync=True),)))

    assert result.branches[0].status in ("synced", "up_to_date")
    assert gs.rev_parse(project["repo"], "HEAD") == gs.rev_parse(project["seed"], "main")


def test_sync_skips_dirty_checked_out_branch_without_stash(project):
    commit(project["seed"], "second on main", filename="m.txt")
    run(project["seed"], "push", "origin", "main")
    (project["repo"] / "dirty.txt").write_text("uncommitted", encoding="utf-8")

    result = gs.sync_repo(project["repo"], options(project, (gs.BranchConfig("main", sync=True),)))

    assert result.branches[0].status == "skipped_dirty"
    assert (project["repo"] / "dirty.txt").exists()


def test_sync_stashes_and_restores_dirty_checked_out_branch(project):
    commit(project["seed"], "second on main", filename="m.txt")
    run(project["seed"], "push", "origin", "main")
    (project["repo"] / "dirty.txt").write_text("uncommitted", encoding="utf-8")

    result = gs.sync_repo(project["repo"], options(project, (gs.BranchConfig("main", sync=True),), stash=True))

    assert result.branches[0].status in ("synced", "up_to_date")
    assert (project["repo"] / "dirty.txt").read_text(encoding="utf-8") == "uncommitted"
    assert gs.rev_parse(project["repo"], "HEAD") == gs.rev_parse(project["seed"], "main")


def test_diverged_branch_rejected_then_forced_with_hard_reset(project):
    run(project["repo"], "checkout", "main")
    commit(project["repo"], "local-only commit", filename="local.txt")  # diverges from origin/main
    commit(project["seed"], "remote-only commit", filename="remote.txt")
    run(project["seed"], "push", "origin", "main")

    rejected = gs.sync_repo(project["repo"], options(project, (gs.BranchConfig("main", sync=True),)))
    assert rejected.branches[0].status == "rejected_non_ff"
    assert (project["repo"] / "local.txt").exists()

    forced = gs.sync_repo(project["repo"], options(project, (gs.BranchConfig("main", sync=True),), hard_reset=True))
    assert forced.branches[0].status == "hard_reset"
    assert not (project["repo"] / "local.txt").exists()
    assert gs.rev_parse(project["repo"], "HEAD") == gs.rev_parse(project["seed"], "main")


def test_missing_remote_reports_repo_error(project):
    run(project["repo"], "remote", "remove", "origin")

    result = gs.sync_repo(project["repo"], options(project, (gs.BranchConfig("main", sync=True),)))

    assert not result.ok
    assert "origin" in result.error


def test_dry_run_touches_nothing(project):
    before = gs.rev_parse(project["repo"], "refs/remotes/origin/main")

    result = gs.sync_repo(project["repo"], options(project, (gs.BranchConfig("main", sync=True),), dry_run=True))

    assert result.branches[0].status == "dry_run"
    assert gs.rev_parse(project["repo"], "refs/remotes/origin/main") == before


# ── CLI helpers ──────────────────────────────────────────────────────────────

def test_parse_branch_spec_defaults_to_fetch():
    assert gs.parse_branch_spec("main") == gs.BranchConfig("main", sync=False)
    assert gs.parse_branch_spec("main:sync") == gs.BranchConfig("main", sync=True)
    assert gs.parse_branch_spec("main:fetch") == gs.BranchConfig("main", sync=False)


def test_parse_branch_spec_rejects_unknown_mode():
    with pytest.raises(ValueError):
        gs.parse_branch_spec("main:delete")
