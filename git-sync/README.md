# git-sync

A local, dependency-free tool that scans a project root for git repositories
and keeps a configured set of branches up to date across all of them in one
run.

Each branch is independently either:

- **fetch** (default) — update the remote-tracking ref (`origin/<branch>`)
  only. The working tree and local branches are never touched.
- **sync** — also fast-forward the local branch to match the remote. If that
  branch is currently checked out, git-sync merges it with `git merge
  --ff-only` instead of moving the ref directly (git refuses to update a
  checked-out branch through a fetch refspec). A branch that has diverged
  from the remote is left alone and reported, not overwritten, unless you
  explicitly pass `--hard-reset`.

Nothing is ever pushed, deleted, or force-pushed. No repository is touched
without a configured branch, and no local commit is discarded without
`--hard-reset`.

## Setup

```powershell
python -m pip install -r requirements.txt   # stdlib only; this is a no-op
Copy-Item config.example.json config.json
# Edit config.json: set "root" to the folder that contains your repos.
```

## Configuration (`config.json`)

```jsonc
{
  "root": "C:/Users/you/project",
  "remote": "origin",
  "max_depth": 4,
  "exclude": ["**/node_modules/**", "**/.venv/**"],
  "branches": [
    { "name": "main", "sync": true },        // fetched AND fast-forwarded locally
    { "name": "develop", "sync": false },     // fetched only (origin/develop updates)
    { "name": "release/2026.1", "sync": false }
  ],
  "stash_local_changes": false,
  "allow_hard_reset": false
}
```

`branches` can list as many entries as you like; give several `sync: true`
entries and each one is fast-forwarded independently — that's how multiple
branches get synced (not just one) in a single pass per repository. Any
branch not marked `sync` is still fetched, so its `origin/<branch>` ref stays
current for later inspection (`git log origin/develop`, diff tools, etc.)
without touching your working tree.

## Run

```powershell
.\run.ps1                       # uses config.json
.\run.ps1 --dry-run             # show what would happen, run nothing
.\run.ps1 --root D:\other\repos --branch main:sync --branch qa:fetch
.\run.ps1 --stash               # stash/pop local changes on a dirty checked-out sync branch
.\run.ps1 --hard-reset          # DESTRUCTIVE: force sync branches to match the remote exactly
```

Or directly: `python git_sync.py --config config.json`.

`--branch` (repeatable) overrides `config.json`'s `branches` list entirely;
everything else (`--root`, `--remote`, `--exclude`, `--hard-reset`, ...) falls
back to `config.json` when not passed.

## Browser UI

```powershell
.\run_web.ps1        # or run_web.bat, or: python git_sync_web.py
```

Opens `http://127.0.0.1:8799` with:

- **Project root & defaults** — browse for a root folder (native picker) and
  set the default branch list, remote, depth, worker count and timeout.
  "Apply default branches to every project" is on by default; turn it off to
  give individual repositories their own branch list.
- **Repositories** — scan the root, see which repos are dirty or missing the
  configured remote, select which ones to include in the next run, and (with
  "apply to all" off) open **Edit branches** per repository to pick from its
  actual local/remote branches.
- **Run sync** — Preview (dry run) or Fetch & sync now. Auto-stash is on by
  default (stash, fast-forward/merge, then restore on the checked-out
  branch); hard reset stays off unless both "Allow hard reset" (config) and
  "Also hard-reset diverged branches this run" are checked. Progress and
  per-branch results stream in live while repos are processed in parallel.
- **Past runs** — the same `outputs/report-*.json` files the CLI writes.

This is the same DevHub tile ("Git Sync") launches now, instead of just
opening the project folder.

## Branch statuses

| Status | Meaning |
| --- | --- |
| `up_to_date` | Already matched the remote; nothing changed |
| `new` / `updated` | Remote-tracking ref advanced (fetch-only branches) |
| `synced` | Local branch fast-forwarded (or newly created) to match the remote |
| `rejected_non_ff` | Local branch has diverged; left untouched — resolve manually or pass `--hard-reset` |
| `skipped_dirty` | Checked-out sync branch has uncommitted changes; pass `--stash` to sync anyway |
| `hard_reset` | `--hard-reset` was used to force the local branch to the remote, discarding divergence |
| `not_found` | Branch doesn't exist on the configured remote |

A repository-level error (not a git repo, remote missing, fetch failed
entirely) is reported separately and makes the run exit non-zero; branch-level
statuses above are informational and don't fail the run by themselves.

Every run also writes a JSON report to `outputs/report-<UTC timestamp>.json`
(override with `--json-report`).

## Safety notes

- Read-only by default: with every branch left at `sync: false`, this only
  ever runs `git fetch`.
- Diverged branches are never overwritten unless you explicitly pass
  `--hard-reset` (or set `"allow_hard_reset": true` in `config.json`).
- A dirty checked-out branch is skipped, not stashed, unless you pass
  `--stash`.
- Repository discovery stops descending once it finds a `.git` folder, so
  nested/submodule checkouts aren't scanned as separate top-level repos.

## Development

```powershell
python -m pip install -r requirements-dev.txt
python -m pytest -q
```

Tests build real temporary git repositories (with a local bare "remote") to
exercise discovery, fetch-only vs sync behavior, fast-forwarding, dirty
working-tree handling, and diverged-branch rejection — no network access
required.
