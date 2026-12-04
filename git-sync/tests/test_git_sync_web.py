"""Tests for the pure config/override logic in git_sync_web.py (no server, no network)."""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import git_sync_web as web  # noqa: E402


def test_load_full_config_fills_in_defaults(tmp_path):
    path = tmp_path / "config.json"
    path.write_text('{"root": "C:/repos", "branches": [{"name": "main", "sync": true}]}', encoding="utf-8")

    config = web.load_full_config(path)

    assert config["root"] == "C:/repos"
    assert config["remote"] == "origin"
    assert config["apply_to_all"] is True
    assert config["repo_overrides"] == {}
    assert config["branches"] == [{"name": "main", "sync": True}]


def test_save_then_load_round_trips(tmp_path):
    path = tmp_path / "config.json"
    data = web.load_full_config(path)
    data["root"] = "D:/projects"
    data["apply_to_all"] = False
    data["repo_overrides"]["repo1"] = {"enabled": True, "branches": [{"name": "qa", "sync": True}]}

    web.save_full_config(data, path)
    reloaded = web.load_full_config(path)

    assert reloaded["root"] == "D:/projects"
    assert reloaded["repo_overrides"]["repo1"]["branches"] == [{"name": "qa", "sync": True}]


def test_resolve_branches_uses_global_default_when_apply_to_all(tmp_path):
    config = {"apply_to_all": True, "branches": [{"name": "main", "sync": True}],
              "repo_overrides": {"repo1": {"enabled": True, "branches": [{"name": "qa", "sync": True}]}}}

    resolved = web.resolve_branches(config, "repo1")

    assert [b.name for b in resolved] == ["main"]


def test_resolve_branches_uses_override_when_apply_to_all_is_off(tmp_path):
    config = {"apply_to_all": False, "branches": [{"name": "main", "sync": True}],
              "repo_overrides": {"repo1": {"enabled": True, "branches": [{"name": "qa", "sync": True}]}}}

    resolved = web.resolve_branches(config, "repo1")

    assert [b.name for b in resolved] == ["qa"]
    assert resolved[0].sync is True


def test_resolve_branches_falls_back_to_global_when_override_disabled(tmp_path):
    config = {"apply_to_all": False, "branches": [{"name": "main", "sync": True}],
              "repo_overrides": {"repo1": {"enabled": False, "branches": [{"name": "qa", "sync": True}]}}}

    resolved = web.resolve_branches(config, "repo1")

    assert [b.name for b in resolved] == ["main"]


def test_resolve_branches_falls_back_to_global_for_unconfigured_repo(tmp_path):
    config = {"apply_to_all": False, "branches": [{"name": "main", "sync": True}], "repo_overrides": {}}

    resolved = web.resolve_branches(config, "repo2")

    assert [b.name for b in resolved] == ["main"]


def test_serialize_repo_result_reports_path_relative_to_root(tmp_path):
    root = tmp_path / "root"
    repo = root / "team" / "service"
    result = __import__("git_sync").RepoResult(path=repo, ok=True, branches=[
        __import__("git_sync").BranchResult(name="main", mode="sync", status="up_to_date"),
    ])

    serialized = web.serialize_repo_result(result, root)

    assert serialized["relative"] == "team/service"
    assert serialized["ok"] is True
    assert serialized["branches"][0]["status"] == "up_to_date"
