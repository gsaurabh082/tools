from __future__ import annotations

import asyncio
from collections import defaultdict
from contextlib import asynccontextmanager
from dataclasses import replace
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, field_validator

from .config import (
    Settings,
    save_gitlab_token,
    save_jenkins_credentials,
    save_jenkins_user,
    save_poll_settings,
)
from .gitlab_client import GitLabClient, GitLabError, parse_mr_url
from .jenkins_client import JenkinsClient, JenkinsError, branch_name_from_job_url
from .merge_tracker import collect_merge_tracker
from .orchestrator import Orchestrator, OrchestratorError
from .store import JsonListStore, new_id, now_iso
from .local_projects import scan_projects
from .templates import get_template, template_summaries

BASE_DIR = Path(__file__).resolve().parent.parent
CONFIRM_HEADER = "X-Jenkins-Chain-Action"


class StepInput(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    jenkins_job_url: str = Field(min_length=8, max_length=2000)
    build_params: dict[str, str] = Field(default_factory=dict)
    gitlab_mr_url: str = Field(default="", max_length=500)
    retry_enabled: bool = True
    max_retries: int | None = Field(default=None, ge=0, le=20)
    retry_delay_seconds: int | None = Field(default=None, ge=5, le=3600)
    wait_for_existing_build: bool = True
    verify_commit_before_merge: bool = True
    wait_for_target_branch_update: bool = True

    @field_validator("jenkins_job_url")
    @classmethod
    def must_be_http(cls, value: str) -> str:
        value = value.strip()
        if not value.startswith("http://") and not value.startswith("https://"):
            raise ValueError("Jenkins job URL must start with http:// or https://")
        return value


class ChainInput(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    steps: list[StepInput] = Field(default_factory=list)


class RunRequest(BaseModel):
    auto_merge_confirmed: bool = False
    force_new_build: bool = False


class JobCheckRequest(BaseModel):
    job_url: str = Field(min_length=8, max_length=2000)


class MrCheckRequest(BaseModel):
    mr_url: str = Field(min_length=8, max_length=500)


class JobSearchRequest(BaseModel):
    query: str = Field(min_length=1, max_length=200)
    origin: str = Field(default="", max_length=300)


class MrSearchRequest(BaseModel):
    project_path: str = Field(min_length=1, max_length=400)
    query: str = Field(default="", max_length=200)
    origin: str = Field(default="", max_length=300)


class TemplateBuildRequest(BaseModel):
    fields: dict[str, str] = Field(default_factory=dict)


class ConfigUpdateRequest(BaseModel):
    jenkins_user: str = Field(default="", max_length=200)
    jenkins_token: str = Field(default="", max_length=500)
    gitlab_token: str = Field(default="", max_length=500)
    poll_seconds: int = Field(default=15, ge=5, le=600)
    max_retries: int = Field(default=2, ge=0, le=20)
    retry_delay_seconds: int = Field(default=30, ge=5, le=3600)


def _build_step_record(step: StepInput) -> dict[str, Any]:
    gitlab_cfg: dict[str, Any] | None = None
    if step.gitlab_mr_url.strip():
        origin, project_path, iid = parse_mr_url(step.gitlab_mr_url)
        gitlab_cfg = {
            "mr_url": step.gitlab_mr_url.strip(),
            "origin": origin,
            "project_path": project_path,
            "mr_iid": iid,
        }
    return {
        "id": new_id(),
        "name": step.name.strip(),
        "jenkins_job_url": step.jenkins_job_url.strip(),
        "build_params": step.build_params,
        "gitlab": gitlab_cfg,
        "retry_enabled": step.retry_enabled,
        "max_retries": step.max_retries,
        "retry_delay_seconds": step.retry_delay_seconds,
        "wait_for_existing_build": step.wait_for_existing_build,
        "verify_commit_before_merge": step.verify_commit_before_merge,
        "wait_for_target_branch_update": step.wait_for_target_branch_update,
    }


def create_app(settings: Settings | None = None, *, env_path: Path | None = None) -> FastAPI:
    resolved_settings = settings or Settings.from_env()
    resolved_env_path = env_path or BASE_DIR / ".env"

    jenkins_client = JenkinsClient(resolved_settings)
    gitlab_client = GitLabClient(resolved_settings)
    chains_store = JsonListStore(BASE_DIR / "data" / "chains.json")
    runs_store = JsonListStore(BASE_DIR / "data" / "runs.json")
    orchestrator = Orchestrator(resolved_settings, jenkins_client, gitlab_client, runs_store)

    state: dict[str, Any] = {"settings": resolved_settings}

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        # Reconnect to whatever was still "running" when this process last
        # exited, instead of silently losing it - see Orchestrator's docstring.
        await orchestrator.resume_persisted_runs()
        yield
        await jenkins_client.close()
        await gitlab_client.close()

    app = FastAPI(
        title="Jenkins Pipeline Chain",
        version="1.0.0",
        description="Local dashboard to chain Jenkins jobs, poll their status, retry failures, and auto-merge GitLab MRs between steps.",
        lifespan=lifespan,
    )
    app.mount("/static", StaticFiles(directory=BASE_DIR / "static"), name="static")

    @app.exception_handler(JenkinsError)
    async def jenkins_error_handler(_: Request, exc: JenkinsError):
        return JSONResponse(status_code=exc.status_code, content={"detail": str(exc)})

    @app.exception_handler(GitLabError)
    async def gitlab_error_handler(_: Request, exc: GitLabError):
        return JSONResponse(status_code=exc.status_code, content={"detail": str(exc)})

    @app.exception_handler(OrchestratorError)
    async def orchestrator_error_handler(_: Request, exc: OrchestratorError):
        return JSONResponse(status_code=409, content={"detail": str(exc)})

    @app.exception_handler(ValueError)
    async def value_error_handler(_: Request, exc: ValueError):
        return JSONResponse(status_code=400, content={"detail": str(exc)})

    @app.get("/", include_in_schema=False)
    async def index() -> FileResponse:
        return FileResponse(BASE_DIR / "templates" / "index.html")

    @app.get("/api/health")
    async def health() -> dict[str, Any]:
        settings = state["settings"]
        return {
            "status": "ok",
            "jenkins_configured": settings.jenkins_configured,
            "gitlab_configured": settings.gitlab_configured,
        }

    @app.get("/api/config")
    async def get_config() -> dict[str, Any]:
        settings = state["settings"]
        return {
            "jenkins_user": settings.jenkins_user,
            "jenkins_configured": settings.jenkins_configured,
            "gitlab_configured": settings.gitlab_configured,
            "gitlab_default_origin": settings.gitlab_default_origin,
            "jenkins_default_origin": settings.jenkins_default_origin,
            "poll_seconds": settings.jenkins_poll_seconds,
            "max_retries": settings.jenkins_max_retries,
            "retry_delay_seconds": settings.jenkins_retry_delay_seconds,
        }

    @app.put("/api/config")
    async def update_config(payload: ConfigUpdateRequest, request: Request) -> dict[str, Any]:
        if request.headers.get(CONFIRM_HEADER) != "save-config":
            raise HTTPException(status_code=400, detail="Confirmation header is missing.")

        settings = state["settings"]
        jenkins_user = payload.jenkins_user.strip()
        jenkins_token = payload.jenkins_token.strip()
        if (jenkins_user or jenkins_token) and not (
            jenkins_user and (jenkins_token or settings.jenkins_configured)
        ):
            raise HTTPException(
                status_code=400,
                detail="Enter both your Jenkins username and API token to configure login.",
            )
        updates: dict[str, Any] = {
            "jenkins_poll_seconds": payload.poll_seconds,
            "jenkins_max_retries": payload.max_retries,
            "jenkins_retry_delay_seconds": payload.retry_delay_seconds,
        }
        save_poll_settings(
            resolved_env_path,
            poll_seconds=payload.poll_seconds,
            max_retries=payload.max_retries,
            retry_delay_seconds=payload.retry_delay_seconds,
        )

        if jenkins_user and jenkins_token:
            save_jenkins_credentials(resolved_env_path, jenkins_user, jenkins_token)
            updates["jenkins_user"] = jenkins_user
            updates["jenkins_token"] = jenkins_token
        elif jenkins_user and settings.jenkins_configured:
            # The token field is intentionally blank after each save. Allow a
            # username update while keeping the existing token in memory/disk.
            save_jenkins_user(resolved_env_path, jenkins_user)
            updates["jenkins_user"] = jenkins_user

        if payload.gitlab_token.strip():
            save_gitlab_token(resolved_env_path, payload.gitlab_token.strip())
            updates["gitlab_token"] = payload.gitlab_token.strip()

        new_settings = replace(settings, **updates)
        state["settings"] = new_settings
        jenkins_client.settings = new_settings
        gitlab_client.settings = new_settings
        orchestrator.reconfigure(new_settings)
        return {"status": "saved"}

    @app.post("/api/jenkins/check")
    async def check_job(payload: JobCheckRequest) -> dict[str, Any]:
        jenkins_client.validate_url(payload.job_url.strip())
        return await jenkins_client.check_job(payload.job_url.strip())

    @app.get("/api/jenkins/test-login")
    async def test_jenkins_login() -> dict[str, Any]:
        return await jenkins_client.test_login()

    @app.get("/api/gitlab/test-login")
    async def test_gitlab_login() -> dict[str, Any]:
        return await gitlab_client.test_login()

    @app.post("/api/gitlab/check-mr")
    async def check_mr(payload: MrCheckRequest) -> dict[str, Any]:
        origin, project_path, iid = parse_mr_url(payload.mr_url)
        mr = await gitlab_client.get_merge_request(origin, project_path, iid)
        return {
            "title": mr.get("title"),
            "state": mr.get("state"),
            "merge_status": mr.get("detailed_merge_status") or mr.get("merge_status"),
            "source_branch": mr.get("source_branch"),
            "target_branch": mr.get("target_branch"),
            "web_url": mr.get("web_url"),
        }

    @app.post("/api/jenkins/search-jobs")
    async def search_jobs(payload: JobSearchRequest) -> dict[str, Any]:
        origin = payload.origin.strip() or state["settings"].jenkins_default_origin
        items = await jenkins_client.search_jobs(origin, payload.query)
        return {"items": items}

    @app.post("/api/gitlab/search-mrs")
    async def search_mrs(payload: MrSearchRequest) -> dict[str, Any]:
        origin = payload.origin.strip() or state["settings"].gitlab_default_origin
        mrs = await gitlab_client.search_merge_requests(origin, payload.project_path.strip(), payload.query)
        return {
            "items": [
                {
                    "iid": mr.get("iid"),
                    "title": mr.get("title"),
                    "source_branch": mr.get("source_branch"),
                    "target_branch": mr.get("target_branch"),
                    "web_url": mr.get("web_url"),
                }
                for mr in mrs
            ]
        }

    @app.get("/api/templates")
    async def list_templates() -> dict[str, Any]:
        return {"items": template_summaries()}

    @app.post("/api/templates/{template_id}/build")
    async def build_template(template_id: str, payload: TemplateBuildRequest) -> dict[str, Any]:
        tmpl = get_template(template_id)
        if tmpl is None:
            raise HTTPException(status_code=404, detail="Template not found.")
        try:
            steps = tmpl["build"](payload.fields)
        except (KeyError, ValueError) as exc:
            raise HTTPException(status_code=400, detail=f"Missing or invalid field: {exc}")
        return {"steps": steps}

    @app.get("/api/local-projects")
    async def list_local_projects() -> dict[str, Any]:
        """Scan local git repos to power the project/branch picker in the chain editor."""
        projects = await asyncio.to_thread(scan_projects)
        return {"items": projects}

    @app.get("/api/templates/suggest")
    async def suggest_templates() -> dict[str, Any]:
        """Scan Jenkins and GitLab to auto-generate ready-to-run chain suggestions.

        Walks the DoseWatch Jenkins folder for active branch jobs, groups them by
        branch name across multibranch pipelines, pairs up MR branches with open
        GitLab MRs (by searching GitLab for a project matching each job name), and
        emits one suggested chain per valid (release-branch × MR) combination.
        """
        settings = state["settings"]
        jenkins_origin = settings.jenkins_default_origin
        gitlab_origin = settings.gitlab_default_origin

        if not jenkins_origin:
            return {"suggestions": [], "scanned_jobs": 0, "note": "No Jenkins origin configured (Settings)."}

        # 1. Scan Jenkins DoseWatch folder (/job/DoseWatch) for multibranch jobs.
        dosewatch_url = f"{jenkins_origin.rstrip('/')}/job/DoseWatch"
        try:
            folder_jobs = await jenkins_client.get_job_tree(dosewatch_url)
        except JenkinsError as exc:
            return {"suggestions": [], "scanned_jobs": 0, "note": str(exc)}

        # Build: job_name -> {branch_name -> job_url}
        job_map: dict[str, dict[str, str]] = {}
        for job in folder_jobs:
            job_name = job.get("name", "")
            if not job_name:
                continue
            branches: dict[str, str] = {}
            for branch in job.get("jobs") or []:
                branch_url = branch.get("url", "")
                branch_name = branch_name_from_job_url(branch_url) or branch.get("name", "")
                if branch_name and branch_url:
                    branches[branch_name] = branch_url
            job_map[job_name] = branches

        # 2. Collect release branches and MR branches per job.
        release_branch_jobs: dict[str, list[str]] = defaultdict(list)  # branch -> [job_name]
        mr_branches: dict[str, dict[int, str]] = defaultdict(dict)     # job_name -> {mr_iid -> url}

        for job_name, branches in job_map.items():
            for branch_name, url in branches.items():
                if branch_name.startswith("release/"):
                    release_branch_jobs[branch_name].append(job_name)
                elif branch_name.upper().startswith("MR-"):
                    try:
                        mr_iid = int(branch_name.split("-", 1)[1])
                        mr_branches[job_name][mr_iid] = url
                    except (ValueError, IndexError):
                        pass

        # 3. Fetch open GitLab MRs for jobs that have MR branches.
        # Prefer local project data (jenkins_job_name → gitlab_project_path) over
        # GitLab name-search so this works without an extra API round-trip.
        local_projects_data = await asyncio.to_thread(scan_projects)
        job_to_gitlab_path: dict[str, str] = {
            p["jenkins_job_name"]: p["gitlab_project_path"]
            for p in local_projects_data
            if p.get("jenkins_job_name") and p.get("gitlab_project_path")
        }

        gitlab_mrs: dict[str, dict[int, dict]] = {}  # job_name -> {iid -> mr}
        if settings.gitlab_configured and gitlab_origin:
            for job_name in mr_branches:
                project_path = job_to_gitlab_path.get(job_name)
                if not project_path:
                    # Fall back to GitLab project search when not in local repos.
                    try:
                        project = await gitlab_client.find_project_by_name(gitlab_origin, job_name)
                        project_path = (project or {}).get("path_with_namespace")
                    except Exception:
                        pass
                if project_path:
                    try:
                        mrs = await gitlab_client.search_merge_requests(gitlab_origin, project_path, "")
                        gitlab_mrs[job_name] = {mr["iid"]: mr for mr in mrs}
                    except Exception:
                        pass

        # 4. Generate chain suggestions.
        def _job_order(name: str) -> tuple[int, str]:
            # "all" / "core" variants before "deliverables" / "installer"
            late = ("deliverable", "installer", "package")
            return (1 if any(w in name.lower() for w in late) else 0, name.lower())

        suggestions: list[dict[str, Any]] = []

        for release_branch, job_names in sorted(release_branch_jobs.items()):
            if len(job_names) < 2:
                continue
            ordered = sorted(set(job_names), key=_job_order)
            last_job = ordered[-1]
            job_mr = mr_branches.get(last_job, {})
            job_gl_mrs = gitlab_mrs.get(last_job, {})

            if job_mr:
                for mr_iid in sorted(job_mr):
                    mr_url = job_mr[mr_iid]
                    gl_mr = job_gl_mrs.get(mr_iid)
                    # If GitLab data available and MR is no longer open, skip.
                    if gl_mr and gl_mr.get("state") != "opened":
                        continue
                    steps: list[dict[str, str]] = [
                        {
                            "name": f"{job} ({release_branch})",
                            "jenkins_job_url": job_map[job][release_branch],
                            "gitlab_mr_url": "",
                        }
                        for job in ordered[:-1]
                    ]
                    mr_label = f"MR-{mr_iid}"
                    steps.append({
                        "name": f"{last_job} {mr_label}",
                        "jenkins_job_url": mr_url,
                        "gitlab_mr_url": gl_mr["web_url"] if gl_mr else "",
                    })
                    steps.append({
                        "name": f"{last_job} ({release_branch})",
                        "jenkins_job_url": job_map[last_job][release_branch],
                        "gitlab_mr_url": "",
                    })
                    upstream_label = " → ".join(ordered[:-1])
                    suggestions.append({
                        "id": f"suggest-{release_branch.replace('/', '-')}-{mr_iid}",
                        "name": f"{release_branch}  •  {upstream_label} → {mr_label} → {last_job}",
                        "tags": [
                            release_branch,
                            mr_label,
                            *([gl_mr["title"][:60]] if gl_mr else []),
                        ],
                        "steps": steps,
                        "updated_at": gl_mr.get("updated_at") if gl_mr else None,
                        "author_name": (gl_mr.get("author") or {}).get("name") if gl_mr else None,
                        "author_username": (gl_mr.get("author") or {}).get("username") if gl_mr else None,
                    })
            else:
                # No MR branches — simple linear chain.
                suggestions.append({
                    "id": f"suggest-{release_branch.replace('/', '-')}",
                    "name": f"{release_branch}  •  {' → '.join(ordered)}",
                    "tags": [release_branch],
                    "steps": [
                        {
                            "name": f"{job} ({release_branch})",
                            "jenkins_job_url": job_map[job][release_branch],
                            "gitlab_mr_url": "",
                        }
                        for job in ordered
                    ],
                    "updated_at": None,
                    "author_name": None,
                    "author_username": None,
                })

        def _is_dosewatch(s: dict) -> bool:
            return any(
                "dosewatch" in (step.get("jenkins_job_url") or "").lower()
                for step in s.get("steps") or []
            )

        # 1st pass: most-recently-updated MR first (ISO string compare works; None → bottom).
        suggestions.sort(key=lambda s: s.get("updated_at") or "0000", reverse=True)
        # 2nd pass (stable): DoseWatch-related suggestions always come before others.
        suggestions.sort(key=lambda s: 0 if _is_dosewatch(s) else 1)

        return {"suggestions": suggestions, "scanned_jobs": len(job_map), "note": None}

    @app.get("/api/chains")
    async def list_chains() -> dict[str, Any]:
        return {"items": await chains_store.list()}

    @app.get("/api/chains/{chain_id}")
    async def get_chain(chain_id: str) -> dict[str, Any]:
        chain = await chains_store.get(chain_id)
        if chain is None:
            raise HTTPException(status_code=404, detail="Chain not found.")
        return chain

    @app.post("/api/chains")
    async def create_chain(payload: ChainInput) -> dict[str, Any]:
        for step in payload.steps:
            jenkins_client.validate_url(step.jenkins_job_url)
        chain = {
            "id": new_id(),
            "name": payload.name.strip(),
            "steps": [_build_step_record(step) for step in payload.steps],
            "created_at": now_iso(),
            "updated_at": now_iso(),
        }
        await chains_store.upsert(chain)
        return chain

    @app.put("/api/chains/{chain_id}")
    async def update_chain(chain_id: str, payload: ChainInput) -> dict[str, Any]:
        existing = await chains_store.get(chain_id)
        if existing is None:
            raise HTTPException(status_code=404, detail="Chain not found.")
        for step in payload.steps:
            jenkins_client.validate_url(step.jenkins_job_url)
        chain = {
            "id": chain_id,
            "name": payload.name.strip(),
            "steps": [_build_step_record(step) for step in payload.steps],
            "created_at": existing.get("created_at", now_iso()),
            "updated_at": now_iso(),
        }
        await chains_store.upsert(chain)
        return chain

    @app.delete("/api/chains/{chain_id}")
    async def delete_chain(chain_id: str) -> dict[str, Any]:
        deleted = await chains_store.delete(chain_id)
        if not deleted:
            raise HTTPException(status_code=404, detail="Chain not found.")
        return {"status": "deleted"}

    @app.post("/api/chains/{chain_id}/run")
    async def run_chain(chain_id: str, payload: RunRequest) -> dict[str, Any]:
        chain = await chains_store.get(chain_id)
        if chain is None:
            raise HTTPException(status_code=404, detail="Chain not found.")
        if not state["settings"].jenkins_configured:
            raise HTTPException(status_code=409, detail="Configure and test Jenkins login in Settings before running a chain.")
        has_gitlab_step = any(step.get("gitlab") for step in chain["steps"])
        if has_gitlab_step and payload.auto_merge_confirmed and not state["settings"].gitlab_configured:
            raise HTTPException(status_code=409, detail="Configure a GitLab token first (Settings).")
        return await orchestrator.start_run(
            chain,
            payload.auto_merge_confirmed,
            force_new_build=payload.force_new_build,
        )

    @app.get("/api/merge-tracker")
    async def merge_tracker() -> dict[str, Any]:
        """Read-only status of every MR linked from a saved chain."""
        if not state["settings"].gitlab_configured:
            return {"items": [], "rollup": [], "note": "Configure a GitLab token (Settings) to track merge requests."}
        return await collect_merge_tracker(await chains_store.list(), gitlab_client)

    @app.get("/api/runs")
    async def list_runs() -> dict[str, Any]:
        # resume_persisted_runs() loads every past run into memory at startup,
        # so the in-memory list already reflects everything on disk.
        return {"items": orchestrator.list_runs()}

    @app.get("/api/runs/{run_id}")
    async def get_run(run_id: str) -> dict[str, Any]:
        run = orchestrator.get_run(run_id)
        if run is None:
            raise HTTPException(status_code=404, detail="Run not found.")
        return run

    @app.post("/api/runs/{run_id}/retrigger")
    async def retrigger_run(run_id: str) -> dict[str, Any]:
        return await orchestrator.retrigger(run_id)

    @app.post("/api/runs/{run_id}/confirm-merge")
    async def confirm_merge(run_id: str, request: Request) -> dict[str, Any]:
        if request.headers.get(CONFIRM_HEADER) != "confirm-merge":
            raise HTTPException(status_code=400, detail="Merge confirmation header is missing.")
        if not state["settings"].gitlab_configured:
            raise HTTPException(status_code=409, detail="Configure a GitLab token first (Settings).")
        return await orchestrator.confirm_merge(run_id)

    @app.post("/api/runs/{run_id}/skip-merge")
    async def skip_merge(run_id: str) -> dict[str, Any]:
        return await orchestrator.skip_merge(run_id)

    @app.post("/api/runs/{run_id}/cancel")
    async def cancel_run(run_id: str) -> dict[str, Any]:
        return await orchestrator.cancel(run_id)

    return app


app = create_app()
