from __future__ import annotations

import asyncio
from typing import Any

from app.gitlab_client import GitLabError
from app.merge_tracker import build_rollup, collect_merge_tracker, summarize_mr

MR_URL_A = "https://gitlab.example.com/dw/dosewatch-all/-/merge_requests/11"
MR_URL_B = "https://gitlab.example.com/dw/dosewatch-deliverables/-/merge_requests/7"


def _step(name: str, mr_url: str | None) -> dict[str, Any]:
    gitlab = None
    if mr_url:
        origin, rest = mr_url.split("/", 3)[0:3], mr_url.split("/", 3)[3]
        project = rest.split("/-/")[0]
        iid = int(rest.rsplit("/", 1)[1])
        gitlab = {
            "mr_url": mr_url,
            "origin": "https://gitlab.example.com",
            "project_path": project,
            "mr_iid": iid,
        }
    return {"id": name, "name": name, "gitlab": gitlab}


class FakeGitLab:
    def __init__(self, mrs: dict[tuple[str, int], Any], refs: dict[str, Any] | None = None) -> None:
        self.mrs = mrs
        self.refs = refs or {}
        self.calls: list[tuple[str, int]] = []

    async def get_merge_request(self, origin: str, project_path: str, iid: int) -> dict[str, Any]:
        self.calls.append((project_path, iid))
        result = self.mrs[(project_path, iid)]
        if isinstance(result, Exception):
            raise result
        return result

    async def get_commit_branches(self, origin: str, project_path: str, sha: str) -> list[str]:
        result = self.refs.get(sha, [])
        if isinstance(result, Exception):
            raise result
        return result


def test_summarize_open_mr_with_conflicts_and_failed_pipeline() -> None:
    row = summarize_mr(
        {
            "title": "Fix",
            "state": "opened",
            "detailed_merge_status": "conflict",
            "has_conflicts": True,
            "source_branch": "feature/x",
            "target_branch": "release/2026.2.0",
            "web_url": "https://gitlab.example.com/x",
            "head_pipeline": {"status": "failed"},
        }
    )
    assert row["state"] == "opened"
    assert row["has_conflicts"] is True
    assert row["pipeline_status"] == "failed"
    assert row["health"] == "blocked"


def test_summarize_mr_without_pipeline_or_conflicts_is_ready_when_mergeable() -> None:
    row = summarize_mr(
        {"state": "opened", "detailed_merge_status": "mergeable", "head_pipeline": None}
    )
    assert row["pipeline_status"] is None
    assert row["health"] == "ready"


def test_summarize_merged_mr_is_done() -> None:
    row = summarize_mr(
        {"state": "merged", "merged_at": "2026-11-30T10:00:00Z", "merge_commit_sha": "abc123"}
    )
    assert row["health"] == "merged"
    assert row["merge_commit_sha"] == "abc123"


def test_collect_dedupes_mrs_and_lists_every_chain_and_step() -> None:
    chains = [
        {"id": "c1", "name": "Release A", "steps": [_step("all", MR_URL_A), _step("no-mr", None)]},
        {"id": "c2", "name": "Release B", "steps": [_step("all again", MR_URL_A), _step("deliv", MR_URL_B)]},
    ]
    client = FakeGitLab(
        {
            ("dw/dosewatch-all", 11): {"state": "opened", "title": "A", "target_branch": "main"},
            ("dw/dosewatch-deliverables", 7): {"state": "opened", "title": "B", "target_branch": "main"},
        }
    )
    result = asyncio.run(collect_merge_tracker(chains, client))
    assert len(result["items"]) == 2
    assert len(client.calls) == 2  # MR A is only fetched once
    row_a = next(r for r in result["items"] if r["mr_url"] == MR_URL_A)
    assert [(u["chain"], u["step"]) for u in row_a["used_by"]] == [
        ("Release A", "all"),
        ("Release B", "all again"),
    ]


def test_collect_isolates_per_mr_errors() -> None:
    chains = [{"id": "c1", "name": "R", "steps": [_step("a", MR_URL_A), _step("b", MR_URL_B)]}]
    client = FakeGitLab(
        {
            ("dw/dosewatch-all", 11): GitLabError("not found", 404),
            ("dw/dosewatch-deliverables", 7): {"state": "opened", "title": "B"},
        }
    )
    result = asyncio.run(collect_merge_tracker(chains, client))
    by_url = {r["mr_url"]: r for r in result["items"]}
    assert by_url[MR_URL_A]["health"] == "error"
    assert "not found" in by_url[MR_URL_A]["error"]
    assert by_url[MR_URL_B]["state"] == "opened"


def test_collect_reports_whether_merge_commit_reached_target_branch() -> None:
    chains = [{"id": "c1", "name": "R", "steps": [_step("a", MR_URL_A), _step("b", MR_URL_B)]}]
    client = FakeGitLab(
        {
            ("dw/dosewatch-all", 11): {
                "state": "merged", "target_branch": "release/2026.2.0", "merge_commit_sha": "sha-a",
            },
            ("dw/dosewatch-deliverables", 7): {
                "state": "merged", "target_branch": "release/2026.2.0", "merge_commit_sha": "sha-b",
            },
        },
        refs={"sha-a": ["main", "release/2026.2.0"], "sha-b": GitLabError("boom", 500)},
    )
    result = asyncio.run(collect_merge_tracker(chains, client))
    by_url = {r["mr_url"]: r for r in result["items"]}
    assert by_url[MR_URL_A]["on_target_branch"] is True
    assert by_url[MR_URL_B]["on_target_branch"] is None  # lookup failed: unknown, not False


def test_collect_with_no_mr_steps_returns_empty() -> None:
    chains = [{"id": "c1", "name": "R", "steps": [_step("a", None)]}]
    result = asyncio.run(collect_merge_tracker(chains, FakeGitLab({})))
    assert result["items"] == []


def _row(project: str, target: str | None, health: str) -> dict[str, Any]:
    return {"project_path": project, "target_branch": target, "health": health}


def test_rollup_groups_by_target_branch_with_per_project_counts() -> None:
    rollup = build_rollup(
        [
            _row("dw/all", "release/2026.3.0", "merged"),
            _row("dw/deliverables", "release/2026.3.0", "ready"),
            _row("dw/all", "release/2026.2.0", "merged"),
            _row("dw/deliverables", "release/2026.3.0", "blocked"),
        ]
    )
    assert [g["target_branch"] for g in rollup] == ["release/2026.2.0", "release/2026.3.0"]
    g = rollup[1]
    assert (g["total"], g["merged"], g["pending"], g["blocked"]) == (3, 1, 1, 1)
    assert g["complete"] is False
    projects = {p["project_path"]: p for p in g["projects"]}
    assert (projects["dw/deliverables"]["merged"], projects["dw/deliverables"]["total"]) == (0, 2)
    assert rollup[0]["complete"] is True


def test_rollup_puts_rows_without_target_under_unknown_and_counts_errors_as_blocked() -> None:
    rollup = build_rollup([_row("dw/all", None, "error"), _row("dw/all", "main", "closed")])
    by_branch = {g["target_branch"]: g for g in rollup}
    assert by_branch["unknown"]["blocked"] == 1
    assert by_branch["main"]["pending"] == 0  # a closed MR is neither pending nor merged
    assert by_branch["main"]["complete"] is False  # closed-unmerged work never counts as complete


def test_collect_includes_rollup() -> None:
    chains = [{"id": "c1", "name": "R", "steps": [_step("a", MR_URL_A)]}]
    client = FakeGitLab({("dw/dosewatch-all", 11): {"state": "opened", "target_branch": "main"}})
    result = asyncio.run(collect_merge_tracker(chains, client))
    assert result["rollup"][0]["target_branch"] == "main"
