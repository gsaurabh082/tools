from __future__ import annotations

from typing import Any, Callable
from urllib.parse import quote

JENKINS_DOSEWATCH_ROOT = "https://jenkins-dose.apps.ge-healthcare.net/job/DoseWatch"


def encode_branch(branch: str) -> str:
    """Match this Jenkins instance's observed double-percent-encoded multibranch
    job URLs (release/2026.2.0 -> release%252F2026.2.0 in the address bar) - see
    JenkinsClient's module docstring for why job URLs are otherwise never
    re-encoded ourselves. A plain name like "MR-1194" round-trips unchanged."""
    once = quote(branch.strip(), safe="")
    return quote(once, safe="")


def _dosewatch_job(job: str, branch: str) -> str:
    return f"{JENKINS_DOSEWATCH_ROOT}/job/{job}/job/{encode_branch(branch)}/"


Blueprint = dict[str, Any]
BuildFn = Callable[[dict[str, str]], list[Blueprint]]

# Every template is deliberately just a "chain builder" - instantiating one
# produces a normal, fully-editable chain (via the same StepInput validation
# as manual entry), not a special locked-down object. Check job / Search MR /
# per-step toggles all still work on the result before you ever run it.
TEMPLATES: list[dict[str, Any]] = [
    {
        "id": "dosewatch-release-train",
        "name": "DoseWatch: build all -> merge MR -> build deliverables",
        "description": (
            "The full release pattern: build dosewatch-all on the release branch, "
            "merge a DoseWatch-Deliverables MR once that succeeds, then build "
            "dosewatch-deliverables on the release branch so it picks up the merge."
        ),
        "fields": [
            {"key": "release_branch", "label": "Release branch", "placeholder": "release/2026.2.0"},
            {"key": "mr_branch_job", "label": "Deliverables MR branch job name", "placeholder": "MR-1194"},
            {
                "key": "mr_url", "label": "GitLab MR URL (auto-merge after dosewatch-all succeeds)",
                "placeholder": "https://gitlab.apps.ge-healthcare.net/.../-/merge_requests/1194",
                "required": False,
            },
        ],
        "build": lambda v: [
            {
                "name": "dosewatch-all",
                "jenkins_job_url": _dosewatch_job("dosewatch-all", v["release_branch"]),
                "gitlab_mr_url": "",
            },
            {
                "name": "dosewatch-deliverables (MR)",
                "jenkins_job_url": _dosewatch_job("dosewatch-deliverables", v["mr_branch_job"]),
                "gitlab_mr_url": v.get("mr_url", ""),
            },
            {
                "name": "dosewatch-deliverables (release)",
                "jenkins_job_url": _dosewatch_job("dosewatch-deliverables", v["release_branch"]),
                "gitlab_mr_url": "",
            },
        ],
    },
    {
        "id": "dosewatch-deliverables-only",
        "name": "DoseWatch: merge Deliverables MR -> build deliverables (release)",
        "description": (
            "Skip rebuilding dosewatch-all - use this when its build already "
            "succeeded separately. Merges the Deliverables MR, then rebuilds "
            "deliverables on the release branch to pick up the merge."
        ),
        "fields": [
            {"key": "release_branch", "label": "Release branch", "placeholder": "release/2026.2.0"},
            {"key": "mr_branch_job", "label": "Deliverables MR branch job name", "placeholder": "MR-1194"},
            {
                "key": "mr_url", "label": "GitLab MR URL",
                "placeholder": "https://gitlab.apps.ge-healthcare.net/.../-/merge_requests/1194",
            },
        ],
        "build": lambda v: [
            {
                "name": "dosewatch-deliverables (MR)",
                "jenkins_job_url": _dosewatch_job("dosewatch-deliverables", v["mr_branch_job"]),
                "gitlab_mr_url": v["mr_url"],
            },
            {
                "name": "dosewatch-deliverables (release)",
                "jenkins_job_url": _dosewatch_job("dosewatch-deliverables", v["release_branch"]),
                "gitlab_mr_url": "",
            },
        ],
    },
    {
        "id": "generic-build-merge-build",
        "name": "Generic: build -> merge MR -> build",
        "description": (
            "Any two Jenkins jobs with a GitLab MR merge in between - not tied to "
            "DoseWatch. Use this for other projects with the same shape of "
            "dependency: a downstream job that only makes sense to run after an "
            "upstream job passes and a related MR is merged."
        ),
        "fields": [
            {"key": "first_job_url", "label": "First Jenkins job URL", "placeholder": "https://.../job/.../job/<branch>/"},
            {
                "key": "mr_url", "label": "GitLab MR URL to merge after the first job succeeds",
                "placeholder": "https://gitlab.../-/merge_requests/123",
            },
            {"key": "second_job_url", "label": "Second Jenkins job URL (runs after the merge)", "placeholder": "https://.../job/.../job/<branch>/"},
        ],
        "build": lambda v: [
            {"name": "Step 1", "jenkins_job_url": v["first_job_url"], "gitlab_mr_url": v["mr_url"]},
            {"name": "Step 2", "jenkins_job_url": v["second_job_url"], "gitlab_mr_url": ""},
        ],
    },
]


def get_template(template_id: str) -> dict[str, Any] | None:
    return next((t for t in TEMPLATES if t["id"] == template_id), None)


def template_summaries() -> list[dict[str, Any]]:
    return [{"id": t["id"], "name": t["name"], "description": t["description"], "fields": t["fields"]} for t in TEMPLATES]
