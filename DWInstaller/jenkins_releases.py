"""Read-only Jenkins release and installer-artifact discovery."""
from __future__ import annotations

import asyncio
import os
import re
import ssl
from pathlib import Path
from urllib.parse import quote, unquote, urlsplit

import httpx
from dotenv import dotenv_values
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from package_details import PackageDetailsRequest, package_details

router = APIRouter(prefix="/api/jenkins", tags=["Jenkins releases"])
ORIGIN = "https://jenkins-dose.apps.ge-healthcare.net"
JOBS = {name: f"{ORIGIN}/job/DoseWatch/job/{name}/" for name in ("dosewatch-all", "dosewatch-deliverables")}
WORKSPACE = Path(__file__).resolve().parent.parent


def client_options() -> dict:
    saved = dotenv_values(WORKSPACE / "Jenkins" / ".env")
    user = os.getenv("JENKINS_USER", saved.get("JENKINS_USER") or "")
    token = os.getenv("JENKINS_API_TOKEN", saved.get("JENKINS_API_TOKEN") or "")
    # Always verify TLS; append the existing corporate CA when available.
    context = ssl.create_default_context()
    ca = os.getenv("JENKINS_CA_BUNDLE", saved.get("JENKINS_CA_BUNDLE") or "")
    bundle = Path(ca) if ca else WORKSPACE / "certs" / "ge-corp-ca-bundle.pem"
    if bundle.is_file():
        context.load_verify_locations(cafile=str(bundle))
    return dict(auth=(user, token) if user and token else None,
                verify=context, timeout=20, follow_redirects=False)


def client() -> httpx.AsyncClient:
    return httpx.AsyncClient(**client_options())


@router.post('/package-details')
async def selected_package_details(request: PackageDetailsRequest) -> dict:
    safe_url(request.zip_url, ORIGIN + '/job/DoseWatch/job/')
    if not re.search(r'/\d+/artifact/[^?#]+\.zip$', request.zip_url, re.I):
        raise HTTPException(422, 'Select an installer ZIP from a numbered Jenkins build.')
    async with client() as connection:
        return await package_details(connection, request.zip_url, client_options(), get_json)


def safe_url(url: str, parent: str) -> str:
    parsed = urlsplit(url)
    if parsed.scheme != "https" or parsed.netloc != urlsplit(ORIGIN).netloc or parsed.username or parsed.password or parsed.query or parsed.fragment or not url.startswith(parent):
        raise HTTPException(502, "Jenkins returned an unexpected job URL.")
    # Reject dot traversal without changing opaque multibranch percent encoding.
    decoded = parsed.path
    for _ in range(3):
        decoded = unquote(decoded)
    if any(part in (".", "..") for part in decoded.split("/")) or "\\" in decoded:
        raise HTTPException(502, "Jenkins returned an invalid job path.")
    return url.rstrip("/") + "/"


async def get_json(connection: httpx.AsyncClient, url: str, tree: str) -> dict:
    try:
        response = await connection.get(url, params={"tree": tree})
    except httpx.RequestError:
        raise HTTPException(502, "Cannot reach Jenkins. Check the corporate network/VPN connection.") from None
    if response.status_code in (401, 403) or response.is_redirect:
        raise HTTPException(401, "Jenkins access requires a username/API token. Configure credentials in the existing Jenkins tool settings, then retry.")
    if response.status_code == 404:
        raise HTTPException(404, "Jenkins job or successful build was not found.")
    if response.status_code != 200:
        raise HTTPException(502, f"Jenkins returned HTTP {response.status_code}.")
    try:
        data = response.json()
        if not isinstance(data, dict):
            raise ValueError
        return data
    except ValueError:
        raise HTTPException(502, "Jenkins returned a sign-in page or invalid JSON. Check Jenkins API access.") from None


async def branches(connection: httpx.AsyncClient, job: str) -> list[dict]:
    root = JOBS[job]
    data = await get_json(connection, root + "api/json", "jobs[name,displayName,url,color]")
    result = []
    for item in data.get("jobs", []):
        name = str(item.get("name", ""))
        for _ in range(2):
            name = unquote(name)
        if not name.startswith("release/") or item.get("color") == "disabled":
            continue
        result.append({"branch": name, "job": job, "job_url": safe_url(str(item.get("url", "")), root)})
    def key(item: dict) -> tuple:
        return tuple(int(n) for n in re.findall(r"\d+", item["branch"])), item["branch"]
    return sorted(result, key=key, reverse=True)


@router.get("/releases")
async def releases() -> dict:
    async with client() as connection:
        items = await branches(connection, "dosewatch-all")
    return {"source_job": JOBS["dosewatch-all"], "releases": items}


class ArtifactRequest(BaseModel):
    branch: str = Field(min_length=1, max_length=255)


async def job_artifacts(connection: httpx.AsyncClient, job: str, branch: str) -> list[dict]:
    selected = next((item for item in await branches(connection, job) if item["branch"] == branch), None)
    if selected is None:
        return []
    build = await get_json(connection, selected["job_url"] + "lastSuccessfulBuild/api/json",
                           "number,result,building,timestamp,artifacts[fileName,relativePath]")
    if build.get("result") != "SUCCESS" or build.get("building"):
        return []
    number = build.get("number")
    if not isinstance(number, int) or isinstance(number, bool) or number < 1:
        raise HTTPException(502, "Jenkins returned an invalid build number.")
    build_url = selected["job_url"] + str(number) + "/"
    result = []
    for artifact in build.get("artifacts", []):
        path = str(artifact.get("relativePath", ""))
        name = path.rsplit("/", 1)[-1]
        if not re.match(r"^(?:dwinstaller|dosewatch|dw_windows-x64)[-_.].*\.zip$", name, re.IGNORECASE):
            continue
        decoded = unquote(path)
        if not path or path.startswith("/") or "\\" in path or any(part in ("", ".", "..") for part in decoded.split("/")):
            raise HTTPException(502, "Jenkins returned an invalid artifact path.")
        result.append({**selected, "build": number, "build_url": build_url, "filename": name,
                       "zip_url": build_url + "artifact/" + quote(path, safe="/"), "timestamp": build.get("timestamp")})
    return result


@router.post("/artifacts")
async def artifacts(request: ArtifactRequest) -> dict:
    if not request.branch.startswith("release/"):
        raise HTTPException(422, "Select a release branch from Jenkins.")
    async with client() as connection:
        results = await asyncio.gather(*(job_artifacts(connection, job, request.branch) for job in JOBS), return_exceptions=True)
    items, warnings = [], []
    for job, result in zip(JOBS, results):
        if isinstance(result, HTTPException):
            warnings.append(f"{job}: {result.detail}")
        elif isinstance(result, Exception):
            warnings.append(f"{job}: artifact discovery failed.")
        else:
            items.extend(result)
    if not items and warnings:
        raise HTTPException(502, " ".join(warnings))
    # Prefer the deliverables job, but require explicit choice if several ZIPs exist.
    items.sort(key=lambda item: (item["job"] != "dosewatch-deliverables", item["filename"]))
    return {"branch": request.branch, "artifacts": items, "warnings": warnings}
