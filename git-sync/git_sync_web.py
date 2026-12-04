#!/usr/bin/env python3
"""git_sync_web.py -- local browser UI for git_sync.py.

Wraps the existing git_sync module (repo discovery, fetch/sync, stash and
hard-reset remediation) with a FastAPI app so folders, branches and
per-project overrides can be picked in a browser instead of edited by hand in
config.json. All git operations still go through git_sync.sync_repo, so the
safety rules there (no push/delete/force-push, diverged branches left alone
unless hard reset is explicitly allowed, dirty branches stashed only when
asked) are unchanged.

Run: python git_sync_web.py  (or double-click run_web.bat)
"""
from __future__ import annotations

import json
import shutil
import socket
import subprocess
import threading
import webbrowser
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path

import uvicorn
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

import git_sync as gs

BASE = Path(__file__).resolve().parent
CONFIG_PATH = BASE / "config.json"
OUTPUT_DIR = BASE / "outputs"
HOST = "127.0.0.1"
PORT = 8799

DEFAULTS = {
    "root": "", "remote": "origin", "max_depth": 4, "exclude": list(gs.DEFAULT_EXCLUDES),
    "branches": [], "stash_local_changes": False, "allow_hard_reset": False,
    "workers": 4, "timeout": 120.0, "apply_to_all": True, "repo_overrides": {},
}

app = FastAPI(title="Git Sync", docs_url=None, redoc_url=None)
app.mount("/static", StaticFiles(directory=BASE / "static"), name="static")

_job_lock = threading.Lock()
_job = {"running": False, "total": 0, "completed": 0, "results": [],
        "started_at": None, "finished_at": None, "report_path": None, "error": None}
_folder_picker_lock = threading.Lock()


# ── config storage ───────────────────────────────────────────────────────────

def load_full_config(path: Path | None = None) -> dict:
    saved = gs.load_config(path or CONFIG_PATH)
    merged = dict(DEFAULTS)
    merged.update(saved)
    merged["exclude"] = list(merged.get("exclude") or DEFAULTS["exclude"])
    merged["branches"] = [dict(b) for b in (merged.get("branches") or [])]
    merged["repo_overrides"] = {k: dict(v) for k, v in (merged.get("repo_overrides") or {}).items()}
    return merged


def save_full_config(data: dict, path: Path | None = None) -> None:
    path = path or CONFIG_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2), encoding="utf-8")


def resolve_branches(config: dict, relative_repo: str) -> list[gs.BranchConfig]:
    """Per-project override wins only when "apply to all" is off and the
    project has its own enabled, non-empty branch list."""
    override = config.get("repo_overrides", {}).get(relative_repo)
    if not config.get("apply_to_all", True) and override and override.get("enabled", True) and override.get("branches"):
        source = override["branches"]
    else:
        source = config.get("branches", [])
    return [gs.BranchConfig(name=b["name"], sync=bool(b.get("sync", False))) for b in source]


def serialize_repo_result(result: gs.RepoResult, root: Path) -> dict:
    try:
        relative = result.path.relative_to(root).as_posix()
    except ValueError:
        relative = str(result.path)
    return {"path": str(result.path), "relative": relative, "ok": result.ok, "error": result.error,
            "branches": [{"name": b.name, "mode": b.mode, "status": b.status, "detail": b.detail}
                         for b in result.branches]}


def _repo_under_root(root: Path, relative: str) -> Path:
    candidate = (root / relative).resolve()
    try:
        candidate.relative_to(root.resolve())
    except ValueError:
        raise HTTPException(400, "Repository path is outside the configured root.") from None
    if not gs.is_git_repo(candidate):
        raise HTTPException(404, "Not a known git repository under the configured root.")
    return candidate


# ── models ───────────────────────────────────────────────────────────────────

class BranchSpec(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    sync: bool = False


class ConfigUpdate(BaseModel):
    root: str = Field(min_length=1, max_length=500)
    remote: str = Field(default="origin", min_length=1, max_length=100)
    max_depth: int = Field(default=4, ge=1, le=12)
    exclude: list[str] = Field(default_factory=lambda: list(gs.DEFAULT_EXCLUDES), max_length=50)
    branches: list[BranchSpec] = Field(default_factory=list, max_length=100)
    stash_local_changes: bool = False
    allow_hard_reset: bool = False
    workers: int = Field(default=4, ge=1, le=16)
    timeout: float = Field(default=120.0, ge=5, le=1800)
    apply_to_all: bool = True


class RepoOverride(BaseModel):
    repo: str = Field(min_length=1, max_length=500)
    enabled: bool = True
    branches: list[BranchSpec] = Field(default_factory=list, max_length=100)


class SyncRequest(BaseModel):
    repos: list[str] | None = None
    stash: bool = True
    hard_reset: bool = False
    dry_run: bool = False


# ── routes: static + health ──────────────────────────────────────────────────

@app.get("/")
def index():
    return FileResponse(BASE / "static/index.html")


@app.get("/api/health")
def health():
    config = load_full_config()
    return {"status": "ready", "root_configured": bool(config.get("root")), "git_available": shutil.which("git") is not None}


# ── routes: config ───────────────────────────────────────────────────────────

@app.get("/api/config")
def get_config():
    return load_full_config()


@app.post("/api/config")
def update_config(body: ConfigUpdate):
    root = Path(body.root)
    if not root.is_dir():
        raise HTTPException(400, "Root folder does not exist on this machine.")
    current = load_full_config()
    current.update(root=str(root), remote=body.remote.strip(), max_depth=body.max_depth,
                   exclude=body.exclude or list(gs.DEFAULT_EXCLUDES),
                   branches=[b.model_dump() for b in body.branches],
                   stash_local_changes=body.stash_local_changes, allow_hard_reset=body.allow_hard_reset,
                   workers=body.workers, timeout=body.timeout, apply_to_all=body.apply_to_all)
    save_full_config(current)
    return current


@app.post("/api/config/repo-override")
def set_repo_override(body: RepoOverride):
    current = load_full_config()
    overrides = current.setdefault("repo_overrides", {})
    if body.branches:
        overrides[body.repo] = {"enabled": body.enabled, "branches": [b.model_dump() for b in body.branches]}
    else:
        overrides.pop(body.repo, None)
    save_full_config(current)
    return current


@app.delete("/api/config/repo-override/{repo:path}")
def delete_repo_override(repo: str):
    current = load_full_config()
    current.get("repo_overrides", {}).pop(repo, None)
    save_full_config(current)
    return current


# ── routes: repository discovery ─────────────────────────────────────────────

@app.get("/api/repos")
def list_repos():
    config = load_full_config()
    if not config.get("root"):
        return {"root": None, "repos": []}
    root = Path(config["root"])
    if not root.is_dir():
        raise HTTPException(400, "Configured root folder does not exist.")
    found = gs.discover_repos(root, config["max_depth"], tuple(config["exclude"]))
    items = []
    for repo in found:
        rel = repo.relative_to(root).as_posix()
        items.append({"path": str(repo), "relative": rel,
                      "current_branch": gs.current_branch(repo), "dirty": gs.is_dirty(repo),
                      "remote_ok": gs.remote_exists(repo, config["remote"]),
                      "override": config.get("repo_overrides", {}).get(rel)})
    return {"root": str(root), "repos": items}


@app.get("/api/repo-branches")
def repo_branches(relative: str):
    config = load_full_config()
    root = Path(config["root"])
    repo = _repo_under_root(root, relative)
    local = gs.run_git(repo, "branch", "--format=%(refname:short)").stdout.split()
    remote = gs.run_git(repo, "branch", "-r", "--format=%(refname:short)").stdout.split()
    remote_names = sorted({r.split("/", 1)[1] for r in remote if "/" in r and not r.endswith("/HEAD")})
    return {"local": sorted(local), "remote": remote_names}


# ── routes: sync job ─────────────────────────────────────────────────────────

def _run_sync_job(root: Path, config: dict, target_repos: list[str] | None,
                  stash: bool, hard_reset: bool, dry_run: bool) -> None:
    repos = gs.discover_repos(root, config["max_depth"], tuple(config["exclude"]))
    if target_repos is not None:
        wanted = set(target_repos)
        repos = [r for r in repos if r.relative_to(root).as_posix() in wanted]
    with _job_lock:
        _job.update(running=True, total=len(repos), completed=0, results=[],
                   started_at=datetime.now(timezone.utc).isoformat(), finished_at=None, report_path=None, error=None)

    def work(repo: Path) -> gs.RepoResult:
        branches = tuple(resolve_branches(config, repo.relative_to(root).as_posix()))
        options = gs.SyncOptions(root=root, remote=config["remote"], branches=branches,
                                 max_depth=config["max_depth"], excludes=tuple(config["exclude"]),
                                 timeout=config["timeout"], stash=stash,
                                 hard_reset=hard_reset and bool(config.get("allow_hard_reset", False)), dry_run=dry_run)
        return gs.sync_repo(repo, options)

    raw_results: list[gs.RepoResult] = []
    try:
        with ThreadPoolExecutor(max_workers=max(1, int(config.get("workers", 4)))) as pool:
            futures = {pool.submit(work, repo): repo for repo in repos}
            for future in as_completed(futures):
                result = future.result()
                raw_results.append(result)
                with _job_lock:
                    _job["results"].append(serialize_repo_result(result, root))
                    _job["completed"] += 1
        if not dry_run:
            OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
            report_path = OUTPUT_DIR / f'report-{datetime.now(timezone.utc):%Y%m%dT%H%M%SZ}.json'
            gs.write_json_report(raw_results, report_path)
            with _job_lock:
                _job["report_path"] = str(report_path)
    except Exception as exc:  # surfaced to the UI rather than crashing the background thread
        with _job_lock:
            _job["error"] = str(exc)
    finally:
        with _job_lock:
            _job["running"] = False
            _job["finished_at"] = datetime.now(timezone.utc).isoformat()


@app.post("/api/sync")
def start_sync(body: SyncRequest):
    with _job_lock:
        if _job["running"]:
            raise HTTPException(409, "A sync is already running.")
    config = load_full_config()
    root = Path(config["root"]) if config.get("root") else None
    if not root or not root.is_dir():
        raise HTTPException(400, "Configure a valid root folder first.")
    if not config.get("branches") and not config.get("repo_overrides"):
        raise HTTPException(400, "Configure at least one branch first.")
    thread = threading.Thread(target=_run_sync_job,
                              args=(root, config, body.repos, body.stash, body.hard_reset, body.dry_run), daemon=True)
    thread.start()
    return {"started": True}


@app.get("/api/sync/status")
def sync_status():
    with _job_lock:
        return dict(_job)


# ── routes: local system helpers ─────────────────────────────────────────────

@app.post("/api/system/select-folder")
def select_folder():
    """Open a native picker on the same machine as this local-only server."""
    if not _folder_picker_lock.acquire(blocking=False):
        raise HTTPException(409, "A folder selection dialog is already open.")
    try:
        try:
            import tkinter as tk
            from tkinter import filedialog
        except ImportError as exc:
            raise HTTPException(501, "The native folder picker is unavailable in this Python installation. Enter the path manually.") from exc
        window = tk.Tk()
        window.withdraw()
        window.attributes("-topmost", True)
        try:
            selected = filedialog.askdirectory(title="Choose the project root to scan", mustexist=True)
        finally:
            window.destroy()
        return {"path": selected}
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(500, f"Could not open the native folder picker: {exc}") from exc
    finally:
        _folder_picker_lock.release()


@app.post("/api/system/open-outputs")
def open_outputs():
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    subprocess.Popen(["explorer.exe", str(OUTPUT_DIR)])
    return {"opened": True}


@app.get("/api/history")
def history():
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    reports = sorted(OUTPUT_DIR.glob("report-*.json"), reverse=True)[:20]
    items = []
    for report in reports:
        try:
            data = json.loads(report.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        repos = data.get("repos", [])
        items.append({"file": report.name, "generated_at": data.get("generated_at"),
                      "repo_count": len(repos), "repo_errors": sum(1 for r in repos if not r.get("ok"))})
    return items


# ── entrypoint ────────────────────────────────────────────────────────────────

def find_free_port(preferred: int) -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        try:
            s.bind((HOST, preferred))
            return preferred
        except OSError:
            pass
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind((HOST, 0))
        return s.getsockname()[1]


def open_browser(port: int) -> None:
    webbrowser.open(f"http://{HOST}:{port}")


if __name__ == "__main__":
    gs._require_git()
    port = find_free_port(PORT)
    print(f"Git Sync: http://{HOST}:{port}")
    threading.Timer(1.0, open_browser, args=(port,)).start()
    uvicorn.run(app, host=HOST, port=port, log_level="warning")
