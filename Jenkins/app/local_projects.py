"""Scan local git project folders to extract GitLab paths, branches, and
infer Jenkins job coordinates.  Used by the suggest endpoint and the
chain-editor's project/branch picker so users never have to type URLs.
"""
from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

_PROJECT_ROOTS: list[Path] = [
    Path(r"C:\Users\250020392\project"),
]

# Map GitLab namespace fragments → Jenkins folder name.
# Add more entries as new Jenkins folders are discovered.
_GITLAB_TO_JENKINS_FOLDER: list[tuple[str, str]] = [
    ("pia_restricted/", "DoseWatch"),
]


def _git(args: list[str], cwd: Path) -> str:
    try:
        r = subprocess.run(
            ["git"] + args, cwd=str(cwd),
            capture_output=True, text=True, timeout=8, check=False,
        )
        return r.stdout.strip() if r.returncode == 0 else ""
    except Exception:
        return ""


def _parse_gitlab_path(remote_url: str) -> str | None:
    if not remote_url:
        return None
    if remote_url.startswith("git@"):
        colon = remote_url.find(":")
        if colon == -1:
            return None
        return remote_url[colon + 1:].removesuffix(".git") or None
    parsed = urlparse(remote_url)
    return parsed.path.lstrip("/").removesuffix(".git") or None


def _infer_jenkins(folder_name: str, gitlab_path: str) -> dict[str, str | None]:
    # Jenkins job name: lowercase, underscores → hyphens, same as GitLab project name
    job_name = folder_name.lower().replace("_", "-").replace(" ", "-")
    jenkins_folder: str | None = None
    for fragment, folder in _GITLAB_TO_JENKINS_FOLDER:
        if fragment in (gitlab_path or ""):
            jenkins_folder = folder
            break
    return {"jenkins_job_name": job_name, "jenkins_folder": jenkins_folder}


def _branches(repo: Path) -> list[str]:
    raw = _git(["branch", "-a", "--format=%(refname:short)"], repo)
    seen: set[str] = set()
    out: list[str] = []
    for line in raw.splitlines():
        b = line.strip()
        if not b or "HEAD" in b:
            continue
        if b.startswith("remotes/origin/"):
            b = b[len("remotes/origin/"):]
        if b not in seen:
            seen.add(b)
            out.append(b)
    # Release branches first, then feature/*, then the rest
    def _key(name: str) -> tuple[int, str]:
        if name.startswith("release/"):
            return (0, name)
        if name.startswith(("feature/", "bugfix/", "epic/")):
            return (1, name)
        if name in ("main", "master"):
            return (2, name)
        return (3, name)
    return sorted(out, key=_key)


def scan_projects(roots: list[Path] | None = None) -> list[dict[str, Any]]:
    roots = roots or _PROJECT_ROOTS
    projects: list[dict[str, Any]] = []
    for root in roots:
        if not root.exists():
            continue
        for entry in sorted(root.iterdir()):
            if not entry.is_dir() or not (entry / ".git").exists():
                continue
            remote_url = _git(["remote", "get-url", "origin"], entry)
            current = _git(["rev-parse", "--abbrev-ref", "HEAD"], entry)
            gitlab_path = _parse_gitlab_path(remote_url)
            jenkins = _infer_jenkins(entry.name, gitlab_path or "")
            projects.append({
                "name": entry.name,
                "gitlab_project_path": gitlab_path,
                "current_branch": current or None,
                "branches": _branches(entry),
                **jenkins,
            })
    return projects
