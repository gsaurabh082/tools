"""git-sync -- fetch and/or fast-forward many git repositories under one root.

Scans a project root for git repositories and, for each one, runs a single
``git fetch`` covering every configured branch. Each branch is independently
either:

- **fetch**  (default): update the remote-tracking ref (``origin/<branch>``)
  only. The working tree and local branches are never touched.
- **sync**: also fast-forward the local branch to match the remote. If that
  branch is currently checked out, a clean fast-forward merge is used instead
  of a direct ref update (git refuses to update a checked-out branch via a
  fetch refspec). Diverged branches are left alone unless ``--hard-reset`` is
  passed explicitly, since that discards local commits.

No push, delete, or force-push is ever performed. Nothing destructive happens
without ``--hard-reset`` (and, for a dirty checked-out branch, ``--stash``).

Status is determined by comparing ref SHAs before and after the fetch, not by
parsing git's (locale-dependent) text output.
"""
from __future__ import annotations

import argparse
import fnmatch
import json
import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

BASE = Path(__file__).resolve().parent
DEFAULT_CONFIG = BASE / "config.json"
DEFAULT_EXCLUDES = ["**/node_modules/**", "**/.venv/**", "**/venv/**", "**/__pycache__/**"]
# Branch statuses that represent a real problem worth a non-zero repo result.
REPO_LEVEL_ERROR_STATUSES = {"error"}


@dataclass(frozen=True)
class BranchConfig:
    name: str
    sync: bool = False


@dataclass(frozen=True)
class SyncOptions:
    root: Path
    remote: str = "origin"
    branches: tuple[BranchConfig, ...] = ()
    max_depth: int = 4
    excludes: tuple[str, ...] = tuple(DEFAULT_EXCLUDES)
    workers: int = 4
    timeout: float = 120.0
    stash: bool = False
    hard_reset: bool = False
    dry_run: bool = False


@dataclass
class BranchResult:
    name: str
    mode: str  # "fetch" or "sync"
    status: str
    detail: str = ""


@dataclass
class RepoResult:
    path: Path
    ok: bool
    branches: list[BranchResult] = field(default_factory=list)
    error: str = ""


# ── git plumbing ─────────────────────────────────────────────────────────────

def _require_git() -> str:
    exe = shutil.which("git")
    if not exe:
        raise SystemExit("git executable not found on PATH.")
    return exe


def run_git(repo: Path, *args: str, timeout: float = 120.0) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["git", *args], cwd=str(repo), capture_output=True, text=True,
        timeout=timeout, encoding="utf-8", errors="replace",
    )


def is_git_repo(path: Path) -> bool:
    return (path / ".git").exists()


def remote_exists(repo: Path, remote: str) -> bool:
    result = run_git(repo, "remote")
    return remote in result.stdout.split()


def is_dirty(repo: Path) -> bool:
    result = run_git(repo, "status", "--porcelain")
    return bool(result.stdout.strip())


def current_branch(repo: Path) -> str | None:
    result = run_git(repo, "rev-parse", "--abbrev-ref", "HEAD")
    name = result.stdout.strip()
    return None if name in ("", "HEAD") else name


def rev_parse(repo: Path, ref: str) -> str | None:
    result = run_git(repo, "rev-parse", "--verify", "--quiet", ref)
    return result.stdout.strip() or None


# ── discovery ────────────────────────────────────────────────────────────────

def discover_repos(root: Path, max_depth: int = 4, excludes: tuple[str, ...] = ()) -> list[Path]:
    """Repositories under root, one level deep at each ``.git`` found (submodules
    and nested checkouts are not descended into once a repo is matched)."""
    root = root.resolve()
    found: list[Path] = []
    # Patterns are typically written gitignore-style ("**/node_modules/**");
    # match on the bare name too so the wildcard wrapper is optional.
    bare_patterns = [p.removeprefix("**/").removesuffix("/**") for p in excludes]

    def excluded(entry: Path) -> bool:
        rel = entry.relative_to(root).as_posix()
        for pattern, bare in zip(excludes, bare_patterns):
            if fnmatch.fnmatch(rel, pattern) or fnmatch.fnmatch(entry.name, bare) or fnmatch.fnmatch(rel, bare):
                return True
        return False

    def walk(path: Path, depth: int) -> None:
        if is_git_repo(path):
            found.append(path)
            return
        if depth >= max_depth:
            return
        try:
            entries = sorted(path.iterdir())
        except OSError:
            return
        for entry in entries:
            if not entry.is_dir() or entry.name.startswith("."):
                continue
            if excluded(entry):
                continue
            walk(entry, depth + 1)

    walk(root, 0)
    return found


# ── sync core ────────────────────────────────────────────────────────────────

def _refspec(remote: str, branch: BranchConfig, head: str | None) -> str:
    # A checked-out branch cannot be updated by a direct ref-mapping refspec;
    # fetch its remote-tracking ref instead and fast-forward it in place below.
    if branch.sync and branch.name != head:
        return f"{branch.name}:{branch.name}"
    return branch.name


def _sync_head_branch(repo: Path, remote: str, branch: BranchConfig, *, stash: bool,
                       hard_reset: bool, timeout: float) -> BranchResult:
    stashed = False
    if is_dirty(repo):
        if not stash:
            return BranchResult(branch.name, "sync", "skipped_dirty",
                                 "Working tree has uncommitted changes; pass --stash to sync anyway")
        pushed = run_git(repo, "stash", "push", "-u", "-m", "git-sync autostash", timeout=timeout)
        stashed = pushed.returncode == 0 and "No local changes" not in pushed.stdout
    merge = run_git(repo, "merge", "--ff-only", f"{remote}/{branch.name}", timeout=timeout)
    result = None
    if merge.returncode != 0:
        if hard_reset:
            reset = run_git(repo, "reset", "--hard", f"{remote}/{branch.name}", timeout=timeout)
            result = BranchResult(branch.name, "sync", "hard_reset" if reset.returncode == 0 else "error",
                                   reset.stderr.strip())
        else:
            result = BranchResult(branch.name, "sync", "rejected_non_ff",
                                   "Checked-out branch has diverged from remote")
    if stashed:
        popped = run_git(repo, "stash", "pop", timeout=timeout)
        if popped.returncode != 0:
            detail = ((result.detail + "; ") if result else "") + "stash pop had conflicts; resolve manually"
            return BranchResult(branch.name, "sync", (result.status if result else "synced_stash_conflict"), detail)
    if result:
        return result
    return BranchResult(branch.name, "sync", "up_to_date")


def sync_repo(repo: Path, options: SyncOptions) -> RepoResult:
    if not is_git_repo(repo):
        return RepoResult(repo, False, error="Not a git repository (.git not found)")
    if not options.branches:
        return RepoResult(repo, False, error="No branches configured")
    if not remote_exists(repo, options.remote):
        return RepoResult(repo, False, error=f'Remote "{options.remote}" not configured')

    if options.dry_run:
        planned = [BranchResult(b.name, "sync" if b.sync else "fetch", "dry_run") for b in options.branches]
        return RepoResult(repo, True, branches=planned)

    head = current_branch(repo)
    before_remote = {b.name: rev_parse(repo, f"refs/remotes/{options.remote}/{b.name}") for b in options.branches}
    before_local = {b.name: rev_parse(repo, f"refs/heads/{b.name}") for b in options.branches if b.sync}

    refspecs = [_refspec(options.remote, b, head) for b in options.branches]
    fetch = run_git(repo, "fetch", "--prune", options.remote, *refspecs, timeout=options.timeout)

    results: list[BranchResult] = []
    for branch in options.branches:
        mode = "sync" if branch.sync else "fetch"
        after_remote = rev_parse(repo, f"refs/remotes/{options.remote}/{branch.name}")
        if after_remote is None:
            results.append(BranchResult(branch.name, mode, "not_found", f"No such branch on {options.remote}"))
            continue
        moved = before_remote[branch.name] != after_remote
        remote_state = "new" if before_remote[branch.name] is None else ("updated" if moved else "up_to_date")

        if not branch.sync:
            results.append(BranchResult(branch.name, mode, remote_state))
            continue
        if branch.name == head:
            results.append(_sync_head_branch(repo, options.remote, branch, stash=options.stash,
                                              hard_reset=options.hard_reset, timeout=options.timeout))
            continue

        after_local = rev_parse(repo, f"refs/heads/{branch.name}")
        if after_local == after_remote:
            results.append(BranchResult(branch.name, mode, "synced" if moved or before_local[branch.name] is None
                                         else "up_to_date"))
        elif before_local[branch.name] is None:
            created = run_git(repo, "branch", branch.name, f"{options.remote}/{branch.name}", timeout=options.timeout)
            results.append(BranchResult(branch.name, mode, "synced" if created.returncode == 0 else "error",
                                         created.stderr.strip()))
        elif options.hard_reset:
            run_git(repo, "branch", "-f", branch.name, f"{options.remote}/{branch.name}", timeout=options.timeout)
            results.append(BranchResult(branch.name, mode, "hard_reset"))
        else:
            results.append(BranchResult(branch.name, mode, "rejected_non_ff",
                                         "Local branch has diverged from remote"))

    ok = fetch.returncode == 0 or all(r.status != "error" for r in results)
    return RepoResult(repo, ok, branches=results, error="" if ok else fetch.stderr.strip())


def sync_all(options: SyncOptions) -> list[RepoResult]:
    repos = discover_repos(options.root, options.max_depth, options.excludes)
    if not repos:
        return []
    with ThreadPoolExecutor(max_workers=max(1, options.workers)) as pool:
        futures = {pool.submit(sync_repo, repo, options): repo for repo in repos}
        results = [future.result() for future in as_completed(futures)]
    return sorted(results, key=lambda r: r.path)


# ── config / CLI ─────────────────────────────────────────────────────────────

def parse_branch_spec(spec: str) -> BranchConfig:
    """"name" or "name:sync" / "name:fetch" (fetch is the default mode)."""
    name, _, mode = spec.partition(":")
    if mode and mode not in ("sync", "fetch"):
        raise ValueError(f'Branch mode must be "sync" or "fetch", got "{mode}" in "{spec}"')
    return BranchConfig(name=name.strip(), sync=(mode == "sync"))


def load_config(path: Path) -> dict:
    if not path.exists():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


def build_options(args: argparse.Namespace) -> SyncOptions:
    config = load_config(args.config)

    root = args.root or config.get("root")
    if not root:
        raise SystemExit("No root directory configured. Pass --root or set it in config.json.")

    if args.branch:
        branches = tuple(parse_branch_spec(spec) for spec in args.branch)
    else:
        branches = tuple(BranchConfig(b["name"], bool(b.get("sync", False))) for b in config.get("branches", []))
    if not branches:
        raise SystemExit("No branches configured. Pass --branch or set them in config.json.")

    excludes = tuple(config.get("exclude", DEFAULT_EXCLUDES)) + tuple(args.exclude or ())

    return SyncOptions(
        root=Path(root),
        remote=args.remote or config.get("remote", "origin"),
        branches=branches,
        max_depth=args.max_depth if args.max_depth is not None else config.get("max_depth", 4),
        excludes=excludes,
        workers=args.workers,
        timeout=args.timeout,
        stash=args.stash or config.get("stash_local_changes", False),
        hard_reset=args.hard_reset if args.hard_reset is not None else config.get("allow_hard_reset", False),
        dry_run=args.dry_run,
    )


def _status_glyph(status: str) -> str:
    if status in ("error", "rejected_non_ff", "skipped_dirty"):
        return "!!"
    if status in ("not_found",):
        return "??"
    if status in ("up_to_date", "dry_run"):
        return ".."
    return "->"


def print_report(results: list[RepoResult], quiet: bool = False) -> None:
    counts = {"repos": len(results), "repo_errors": 0}
    for repo in results:
        if not repo.ok:
            counts["repo_errors"] += 1
        if not quiet:
            print(f"\n{repo.path}")
            if repo.error:
                print(f"  !! {repo.error}")
        for branch in repo.branches:
            counts[branch.status] = counts.get(branch.status, 0) + 1
            if not quiet:
                extra = f" — {branch.detail}" if branch.detail else ""
                print(f"  {_status_glyph(branch.status)} [{branch.mode}] {branch.name}: {branch.status}{extra}")
    print("\nSummary:", ", ".join(f"{key}={value}" for key, value in counts.items()))


def write_json_report(results: list[RepoResult], path: Path) -> None:
    payload = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "repos": [
            {
                "path": str(repo.path),
                "ok": repo.ok,
                "error": repo.error,
                "branches": [vars(b) for b in repo.branches],
            }
            for repo in results
        ],
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2), encoding="utf-8")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG, help="Path to config.json")
    parser.add_argument("--root", help="Directory to scan for git repositories")
    parser.add_argument("--remote", help='Remote name to fetch from (default: "origin")')
    parser.add_argument("--branch", action="append",
                         help='Branch to process, "name" (fetch-only) or "name:sync". Repeatable. '
                              "Overrides config.json entirely when given.")
    parser.add_argument("--max-depth", type=int, default=None, help="Max directory depth to search (default: 4)")
    parser.add_argument("--exclude", action="append", help="Extra glob pattern to skip (repeatable)")
    parser.add_argument("--workers", type=int, default=4, help="Repositories to process in parallel (default: 4)")
    parser.add_argument("--timeout", type=float, default=120.0, help="Per-git-command timeout in seconds")
    parser.add_argument("--stash", action="store_true",
                         help="Stash/pop uncommitted changes on the checked-out sync branch instead of skipping it")
    parser.add_argument("--hard-reset", action=argparse.BooleanOptionalAction, default=None,
                         help="DESTRUCTIVE: force sync branches to exactly match the remote, discarding "
                              "diverged local commits. Off unless passed or enabled in config.json.")
    parser.add_argument("--dry-run", action="store_true", help="Show planned actions without running git")
    parser.add_argument("--json-report", type=Path, default=None,
                         help="Write a JSON report (default: outputs/report-<timestamp>.json)")
    parser.add_argument("--quiet", action="store_true", help="Only print the final summary line")
    return parser


def main(argv: list[str] | None = None) -> int:
    _require_git()
    args = build_parser().parse_args(argv)
    options = build_options(args)

    results = sync_all(options)
    if not results:
        print(f"No git repositories found under {options.root}")
        return 0

    print_report(results, quiet=args.quiet)
    report_path = args.json_report or (BASE / "outputs" / f'report-{datetime.now(timezone.utc):%Y%m%dT%H%M%SZ}.json')
    write_json_report(results, report_path)
    print(f"\nJSON report: {report_path}")

    return 1 if any(not r.ok for r in results) else 0


if __name__ == "__main__":
    sys.exit(main())
