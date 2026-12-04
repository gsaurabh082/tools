"""DICOM scan reports as a local web tool. Run: uvicorn scanweb.main:app --host 127.0.0.1 --port 0"""

from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse
from pydantic import BaseModel, Field

from . import core

STATIC = Path(__file__).parent / "static"

app = FastAPI(title="DICOM scan reports", version="1.0.0")


class ScanRequest(BaseModel):
    root: str = Field(min_length=1, max_length=1000)
    writeReports: bool = False


class FindRequest(BaseModel):
    root: str = Field(min_length=1, max_length=1000)
    studyUid: str = Field(min_length=1, max_length=128)


def _job(job_id: str) -> core.Job:
    job = core.get(job_id)
    if job is None:
        raise HTTPException(404, "Scan not found.")
    return job


@app.get("/", include_in_schema=False)
def index() -> FileResponse:
    return FileResponse(STATIC / "index.html", headers={"Cache-Control": "no-store"})


@app.get("/api/health")
def health() -> dict:
    return {"status": "ok", "service": "DICOM scan reports"}


@app.get("/api/browse")
def browse(path: str = Query(default="", max_length=1000)) -> dict:
    try:
        return core.list_directories(path)
    except ValueError as error:
        raise HTTPException(400, str(error)) from error


@app.post("/api/scans", status_code=202)
def start_scan(request: ScanRequest) -> dict:
    try:
        return core.start_scan(request.root, write_reports=request.writeReports).summary()
    except ValueError as error:
        raise HTTPException(400, str(error)) from error


@app.post("/api/find", status_code=202)
def start_find(request: FindRequest) -> dict:
    try:
        return core.start_find(request.root, request.studyUid).summary()
    except ValueError as error:
        raise HTTPException(400, str(error)) from error


@app.get("/api/scans")
def recent() -> list[dict]:
    return core.recent()


@app.get("/api/scans/{job_id}")
def status(job_id: str) -> dict:
    return _job(job_id).summary()


@app.get("/api/scans/{job_id}/results")
def results(job_id: str) -> dict:
    return _job(job_id).full()


@app.post("/api/scans/{job_id}/cancel")
def cancel(job_id: str) -> dict:
    if not core.cancel(job_id):
        raise HTTPException(409, "That scan is not running.")
    return {"cancelled": job_id}


@app.get("/api/scans/{job_id}/export")
def export(job_id: str, kind: str = Query(pattern="^(category-md|category-csv|studies-csv|json)$")):
    job = _job(job_id)
    stem = f"dicom-scan-{job.id}"
    if kind == "json":
        return JSONResponse(job.full(), headers={"Content-Disposition": f'attachment; filename="{stem}.json"'})
    if kind == "category-md":
        body, name, mime = job.category_md, f"{stem}-categories.md", "text/markdown"
    elif kind == "category-csv":
        body = core.rows_to_csv(job.category_rows, ["Manufacturer", "Model", "Modality", "Tag", "Present", "UsedFor"])
        name, mime = f"{stem}-categories.csv", "text/csv"
    else:
        body, name, mime = core.studies_csv(job), f"{stem}-series.csv", "text/csv"
    return PlainTextResponse(body, media_type=mime, headers={"Content-Disposition": f'attachment; filename="{name}"'})
