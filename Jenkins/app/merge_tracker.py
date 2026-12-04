"""Read-only overview of every GitLab merge request referenced by saved chains.

Nothing here merges, retriggers or writes anything: it only reads MR state from
GitLab so the dashboard can show, in one place, what is merged and what isn't.
"""
from __future__ import annotations

import asyncio
from typing import Any

from .gitlab_client import GitLabError

# Bound concurrent GitLab calls so a large set of chains can't flood the server.
_MAX_CONCURRENCY = 5


def _health(mr: dict[str, Any], pipeline_status: str | None) -> str:
    state = mr.get("state")
    if state == "merged":
        return "merged"
    if state == "closed":
        return "closed"
    merge_status = mr.get("detailed_merge_status") or mr.get("merge_status")
    if mr.get("has_conflicts") or pipeline_status in ("failed", "canceled"):
        return "blocked"
    if merge_status in ("mergeable", "can_be_merged"):
        return "ready"
    return "pending"


def summarize_mr(mr: dict[str, Any]) -> dict[str, Any]:
    pipeline = mr.get("head_pipeline") or {}
    pipeline_status = pipeline.get("status") if isinstance(pipeline, dict) else None
    return {
        "title": mr.get("title"),
        "state": mr.get("state"),
        "merge_status": mr.get("detailed_merge_status") or mr.get("merge_status"),
        "has_conflicts": bool(mr.get("has_conflicts")),
        "pipeline_status": pipeline_status,
        "source_branch": mr.get("source_branch"),
        "target_branch": mr.get("target_branch"),
        "merged_at": mr.get("merged_at"),
        "merge_commit_sha": mr.get("merge_commit_sha"),
        "web_url": mr.get("web_url"),
        "health": _health(mr, pipeline_status),
    }


async def _fetch_row(client: Any, ref: dict[str, Any], sem: asyncio.Semaphore) -> dict[str, Any]:
    base = {
        "mr_url": ref["mr_url"],
        "project_path": ref["project_path"],
        "iid": ref["mr_iid"],
        "used_by": ref["used_by"],
        "error": None,
        "on_target_branch": None,
    }
    async with sem:
        try:
            mr = await client.get_merge_request(ref["origin"], ref["project_path"], ref["mr_iid"])
        except (GitLabError, ValueError) as exc:
            return {**base, "state": None, "health": "error", "error": str(exc)}
        row = {**base, **summarize_mr(mr)}
        sha = row.get("merge_commit_sha")
        if row["state"] == "merged" and sha:
            try:
                branches = await client.get_commit_branches(ref["origin"], ref["project_path"], sha)
                row["on_target_branch"] = row.get("target_branch") in branches
            except GitLabError:
                # Unknown, not False: a failed lookup must not look like "not merged".
                row["on_target_branch"] = None
        return row


async def collect_merge_tracker(chains: list[dict[str, Any]], client: Any) -> dict[str, Any]:
    refs: dict[str, dict[str, Any]] = {}
    for chain in chains:
        for step in chain.get("steps", []):
            gitlab = step.get("gitlab")
            if not gitlab or not gitlab.get("mr_url"):
                continue
            ref = refs.setdefault(
                gitlab["mr_url"],
                {
                    "mr_url": gitlab["mr_url"],
                    "origin": gitlab["origin"],
                    "project_path": gitlab["project_path"],
                    "mr_iid": gitlab["mr_iid"],
                    "used_by": [],
                },
            )
            ref["used_by"].append({"chain": chain.get("name"), "step": step.get("name")})

    sem = asyncio.Semaphore(_MAX_CONCURRENCY)
    rows = list(await asyncio.gather(*(_fetch_row(client, ref, sem) for ref in refs.values())))
    return {"items": rows, "rollup": build_rollup(rows)}


def build_rollup(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Group tracker rows by target branch (the release) with per-repo counts.

    A group is only "complete" when every MR in it is merged: closed-unmerged and
    errored MRs mean work didn't land, so they must never read as done.
    """
    groups: dict[str, dict[str, Any]] = {}
    for row in rows:
        branch = row.get("target_branch") or "unknown"
        group = groups.setdefault(
            branch,
            {"target_branch": branch, "total": 0, "merged": 0, "pending": 0, "blocked": 0, "projects": {}},
        )
        project = group["projects"].setdefault(
            row.get("project_path") or "unknown",
            {"project_path": row.get("project_path") or "unknown", "merged": 0, "total": 0},
        )
        health = row.get("health")
        group["total"] += 1
        project["total"] += 1
        if health == "merged":
            group["merged"] += 1
            project["merged"] += 1
        elif health in ("blocked", "error"):
            group["blocked"] += 1
        elif health in ("ready", "pending"):
            group["pending"] += 1
    result = []
    for branch in sorted(groups):
        group = groups[branch]
        group["projects"] = sorted(group["projects"].values(), key=lambda p: p["project_path"])
        group["complete"] = group["total"] > 0 and group["merged"] == group["total"]
        result.append(group)
    return result
