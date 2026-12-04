from __future__ import annotations

import csv
import io
import json
import threading
from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException, Query, Request, Response
from fastapi.responses import HTMLResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from sqlalchemy import case, func, select
from sqlalchemy.orm import Session, selectinload

from .config import APP_DATA_DIR, DEFAULT_SETTINGS
from .database import Base, SessionLocal, configure_sqlite, engine, get_db
from .models import AppSetting, DicomFile, DicomTag, IndexJob
from .schemas import AdvancedSearch, BulkMetadataEdit, ClaudeScriptRequest, CompareRequest, DatasetPreparePreviewRequest, DatasetPrepareRequest, DicomTagEdit, IndexRequest, SettingsUpdate
from .services.claude_cli_service import generate_script
from .services.compare_service import compare_files
from .services.dicom_edit_service import DicomEditError, edit_dicom_batch, restore_dicom_batch
from .services.dataset_prepare_service import DatasetPrepareError, copy_filtered_dataset
from .services.external_viewer_service import open_containing_folder, open_external_viewer
from .services.indexer import IndexManager
from .services.preview_service import PreviewError, preview_png
from .services.privacy_service import redact_file, safe_value, settings_dict
from .services.search_service import search_files
from .services.tag_catalog_service import USE_CASES, tag_catalog

app = FastAPI(title="Dicom Insight", version="0.2.0", docs_url="/api/docs")
app.mount("/static", StaticFiles(directory=Path(__file__).parent / "static"), name="static")
templates = Jinja2Templates(directory=Path(__file__).parent / "templates")
index_manager = IndexManager()
folder_picker_lock = threading.Lock()


@app.on_event("startup")
def startup() -> None:
    configure_sqlite()
    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    try:
        for key, value in DEFAULT_SETTINGS.items():
            if db.get(AppSetting, key) is None:
                db.add(AppSetting(key=key, value=value))
        db.commit()
    finally:
        db.close()


def file_or_404(db: Session, file_id: int, tags: bool = False) -> DicomFile:
    statement = select(DicomFile).where(DicomFile.id == file_id)
    if tags: statement = statement.options(selectinload(DicomFile.tags))
    item = db.scalar(statement)
    if not item: raise HTTPException(404, "DICOM file not found")
    return item


def public_settings(db: Session) -> dict[str, object]:
    result = settings_dict(db)
    for key in ("mask_patient_name", "mask_patient_id", "external_viewer_enabled", "claude_enabled", "claude_allow_metadata"):
        result[key] = str(result[key]).lower() == "true"
    return result


def error_response(exc: Exception):
    return JSONResponse(status_code=400, content={"detail": str(exc)})


# Browser pages
@app.get("/", response_class=HTMLResponse)
def dashboard_page(request: Request): return templates.TemplateResponse(request, "dashboard.html")


@app.get("/search", response_class=HTMLResponse)
def search_page(request: Request): return templates.TemplateResponse(request, "search.html")


@app.get("/tags", response_class=HTMLResponse)
def tag_catalog_page(request: Request): return templates.TemplateResponse(request, "tag_catalog.html")


@app.get("/hierarchy", response_class=HTMLResponse)
def hierarchy_page(request: Request): return templates.TemplateResponse(request, "hierarchy.html")


@app.get("/files/{file_id}", response_class=HTMLResponse)
def file_page(request: Request, file_id: int): return templates.TemplateResponse(request, "file_detail.html", {"file_id": file_id})


@app.get("/compare", response_class=HTMLResponse)
def compare_page(request: Request): return templates.TemplateResponse(request, "compare.html")


@app.get("/settings", response_class=HTMLResponse)
def settings_page(request: Request): return templates.TemplateResponse(request, "settings.html")


@app.get("/prepare", response_class=HTMLResponse)
def prepare_page(request: Request): return templates.TemplateResponse(request, "prepare_dataset.html")


# Health, dashboard, and settings
@app.get("/api/health")
def health(): return {"status": "ok", "local_only": True, "diagnostic_use": False}


@app.get("/api/dashboard")
def dashboard(db: Session = Depends(get_db)):
    total = db.scalar(select(func.count(DicomFile.id))) or 0
    valid = db.scalar(select(func.count(DicomFile.id)).where(DicomFile.is_valid_dicom.is_(True))) or 0
    errors = db.scalar(select(func.count(DicomFile.id)).where(DicomFile.parse_error.is_not(None))) or 0
    studies = db.scalar(select(func.count(func.distinct(DicomFile.study_uid))).where(DicomFile.study_uid.is_not(None))) or 0
    series = db.scalar(select(func.count(func.distinct(DicomFile.series_uid))).where(DicomFile.series_uid.is_not(None))) or 0
    duplicates = db.scalar(select(func.count()).select_from(select(DicomFile.sop_uid).where(DicomFile.sop_uid.is_not(None)).group_by(DicomFile.sop_uid).having(func.count(DicomFile.id) > 1).subquery())) or 0
    modalities = db.execute(select(DicomFile.modality, func.count(DicomFile.id)).group_by(DicomFile.modality).order_by(func.count(DicomFile.id).desc())).all()
    recent_studies = db.execute(
        select(
            DicomFile.study_uid,
            DicomFile.study_date,
            DicomFile.study_description,
            DicomFile.patient_id,
            func.count(DicomFile.id).label("file_count"),
        )
        .where(DicomFile.study_uid.is_not(None))
        .group_by(DicomFile.study_uid, DicomFile.study_date, DicomFile.study_description, DicomFile.patient_id)
        .order_by(DicomFile.study_date.desc())
        .limit(6)
    ).all()
    recent_errors = db.scalars(select(DicomFile).where(DicomFile.parse_error.is_not(None)).order_by(DicomFile.updated_at.desc()).limit(10)).all()
    settings = settings_dict(db)
    return {"counts": {"files": total, "valid": valid, "invalid": total-valid, "studies": studies, "series": series, "instances": valid, "duplicate_sop": duplicates, "private_tags": db.scalar(select(func.count(DicomTag.id)).where(DicomTag.is_private.is_(True))) or 0}, "modalities": [{"modality": m or "(not set)", "count": count} for m, count in modalities], "recent_studies": [{"study_uid": row.study_uid, "study_date": row.study_date, "study_description": row.study_description, "patient_id": safe_value("PatientID", row.patient_id, settings), "file_count": row.file_count} for row in recent_studies], "recent_errors": [redact_file(f, settings) for f in recent_errors], "job": job_status(db)}


@app.get("/api/settings")
def get_settings(db: Session = Depends(get_db)): return public_settings(db)


@app.put("/api/settings")
def put_settings(update: SettingsUpdate, db: Session = Depends(get_db)):
    for key, value in update.model_dump(exclude_none=True).items():
        row = db.get(AppSetting, key)
        if row is None: row = AppSetting(key=key); db.add(row)
        row.value = str(value).lower() if isinstance(value, bool) else str(value)
    db.commit()
    return public_settings(db)


def _select_local_folder(title: str) -> str:
    """Open a native folder picker on the same machine as this local-only server."""
    if not folder_picker_lock.acquire(blocking=False):
        raise HTTPException(409, "A folder selection dialog is already open.")
    try:
        try:
            import tkinter as tk
            from tkinter import filedialog
        except ImportError as exc:
            raise HTTPException(501, "The native folder picker is unavailable in this Python installation. Enter the path manually.") from exc
        root = tk.Tk()
        root.withdraw()
        root.attributes("-topmost", True)
        try:
            selected = filedialog.askdirectory(title=title, mustexist=True)
        finally:
            root.destroy()
        return selected
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(500, f"Could not open the native folder picker: {exc}") from exc
    finally:
        folder_picker_lock.release()


@app.post("/api/system/select-folder")
def select_folder():
    return {"path": _select_local_folder("Choose DICOM root folder")}


@app.post("/api/system/select-output-parent")
def select_output_parent():
    return {"path": _select_local_folder("Choose the parent folder for the prepared dataset")}


# Indexing
def job_status(db: Session):
    job = db.scalar(select(IndexJob).order_by(IndexJob.id.desc()))
    return {"status": "idle", "scanned": 0, "indexed": 0, "errors": 0, "message": "No indexing job started."} if not job else {"id": job.id, "status": job.status, "root_path": job.root_path, "scanned": job.scanned, "indexed": job.indexed, "errors": job.errors, "message": job.message, "started_at": job.started_at.isoformat(), "ended_at": job.ended_at.isoformat() if job.ended_at else None}


@app.post("/api/index/start")
def start_index(request: IndexRequest, db: Session = Depends(get_db)):
    root = request.root_path or settings_dict(db).get("dicom_root", "")
    if not root: raise HTTPException(400, "Choose a local DICOM root folder first.")
    try:
        job = index_manager.start(root)
        row = db.get(AppSetting, "dicom_root"); row.value = str(Path(root).expanduser()); db.commit()
        return {"id": job.id, "status": job.status, "root_path": job.root_path}
    except (ValueError, RuntimeError) as exc: raise HTTPException(400, str(exc))


@app.get("/api/index/status")
def index_status(db: Session = Depends(get_db)): return job_status(db)


@app.post("/api/index/stop")
def stop_index(): return {"stopping": index_manager.stop()}


@app.post("/api/index/rescan")
def rescan(db: Session = Depends(get_db)):
    return start_index(IndexRequest(), db)


# Searching, exports, and hierarchy
def result_payload(files: list[DicomFile], total: int, criteria: dict, db: Session):
    return {"items": [redact_file(item, settings_dict(db)) for item in files], "total": total, "page": criteria.get("page", 1), "page_size": criteria.get("page_size", 50)}


@app.get("/api/search")
def search(q: str = "", page: int = Query(1, ge=1), page_size: int = Query(50, ge=1, le=250), db: Session = Depends(get_db)):
    criteria = {"q": q, "page": page, "page_size": page_size}; files, total = search_files(db, criteria); return result_payload(files, total, criteria, db)


@app.post("/api/search/advanced")
def advanced_search(criteria: AdvancedSearch, db: Session = Depends(get_db)):
    payload = criteria.model_dump(); files, total = search_files(db, payload); return result_payload(files, total, payload, db)


@app.post("/api/datasets/prepare/preview")
def preview_prepared_dataset(request: DatasetPreparePreviewRequest, db: Session = Depends(get_db)):
    criteria = {**request.criteria.model_dump(), "valid_only": True, "page": 1, "page_size": 8}
    if not _has_dataset_filters(criteria):
        raise HTTPException(400, "Add at least one search, modality, date, or tag condition before previewing.")
    files, total = search_files(db, criteria)
    return {
        "matched": total,
        "examples": [
            {"file_name": item.file_name, "modality": item.modality, "study_date": item.study_date}
            for item in files
        ],
        "maximum_files": 20_000,
    }


@app.post("/api/datasets/prepare")
def prepare_dataset(request: DatasetPrepareRequest, db: Session = Depends(get_db)):
    root = _configured_dicom_root(db)
    latest_job = db.scalar(select(IndexJob).order_by(IndexJob.id.desc()))
    if latest_job and latest_job.status == "running":
        raise HTTPException(409, "Wait for indexing to finish before creating a dataset copy.")
    criteria = request.criteria.model_dump()
    if not _has_dataset_filters(criteria):
        raise HTTPException(400, "Add at least one search, modality, date, or tag condition before copying.")
    try:
        return copy_filtered_dataset(db, root, request.destination_path, criteria)
    except DatasetPrepareError as exc:
        raise HTTPException(400, str(exc)) from exc


def _has_dataset_filters(criteria: dict) -> bool:
    return bool(
        str(criteria.get("q") or "").strip()
        or str(criteria.get("modality") or "").strip()
        or criteria.get("date_from")
        or criteria.get("date_to")
        or criteria.get("tag")
        or criteria.get("tag_filters")
        or criteria.get("errors_only")
        or criteria.get("duplicate_sop")
    )


@app.post("/api/search/results/bulk-metadata")
def bulk_edit_metadata(edit: BulkMetadataEdit, db: Session = Depends(get_db)):
    value = edit.value.strip()
    if not value:
        raise HTTPException(422, "Enter a non-empty value.")
    fields = {
        "study_description": ("StudyDescription", "0008,1030"),
        "accession_number": ("AccessionNumber", "0008,0050"),
        "series_description": ("SeriesDescription", "0008,103E"),
        "protocol_name": ("ProtocolName", "0018,1030"),
        "body_part": ("BodyPartExamined", "0018,0015"),
        "manufacturer": ("Manufacturer", "0008,0070"),
    }
    keyword, tag_id = fields[edit.field]
    file_ids = list(dict.fromkeys(edit.file_ids))
    files = db.scalars(
        select(DicomFile).options(selectinload(DicomFile.tags)).where(DicomFile.id.in_(file_ids))
    ).all()
    if len(files) != len(file_ids):
        raise HTTPException(404, "One or more selected results are no longer available.")
    if any(not item.is_valid_dicom for item in files):
        raise HTTPException(400, "Bulk metadata edits are available only for valid DICOM files.")

    for item in files:
        setattr(item, edit.field, value)
        for tag in item.tags:
            if tag.keyword == keyword or tag.tag.upper() == tag_id:
                tag.value = value
                tag.value_normalized = value.lower()
        try:
            flattened = json.loads(item.full_json or "[]")
        except (TypeError, ValueError) as exc:
            raise HTTPException(409, f"Indexed tag data for file {item.id} is unreadable; no edits were saved.") from exc
        for tag in flattened:
            if tag.get("keyword") == keyword or tag.get("tag", "").upper() == tag_id:
                tag["value"] = value
        item.full_json = json.dumps(flattened, ensure_ascii=False)

    db.commit()
    return {"updated": len(files), "field": edit.field, "value": value, "source_files_changed": False}


def _configured_dicom_root(db: Session) -> Path:
    root_value = settings_dict(db).get("dicom_root", "")
    if not root_value:
        latest_job = db.scalar(select(IndexJob).order_by(IndexJob.id.desc()))
        root_value = latest_job.root_path if latest_job else ""
    if not root_value:
        raise HTTPException(400, "Configure a DICOM root folder before editing source files.")
    root = Path(root_value).expanduser()
    if not root.is_dir():
        raise HTTPException(400, "The configured DICOM root folder is unavailable.")
    return root.resolve(strict=True)


@app.post("/api/dicom/tags/edit")
def edit_dicom_tags(edit: DicomTagEdit, db: Session = Depends(get_db)):
    file_ids = list(dict.fromkeys(edit.file_ids))
    files = db.scalars(select(DicomFile).where(DicomFile.id.in_(file_ids))).all()
    if len(files) != len(file_ids):
        raise HTTPException(404, "One or more selected DICOM files are no longer indexed.")
    if any(not item.is_valid_dicom for item in files):
        raise HTTPException(400, "Only valid indexed DICOM files can be edited.")
    if any(not item.file_hash for item in files):
        raise HTTPException(409, "One or more files have no indexed integrity hash; re-index before editing.")

    root = _configured_dicom_root(db)
    targets = [(item.id, item.file_path, item.file_hash) for item in files]
    backup_id = None
    try:
        result = edit_dicom_batch(
            targets, edit.operation, edit.tag, edit.value,
            APP_DATA_DIR / "dicom-backups", root, edit.vr,
        )
        backup_id = result["backup_id"]
        for item in files:
            path = Path(item.file_path)
            index_manager._index_file(db, path, path.stat(), item)
        db.commit()
        return {**result, "source_files_changed": True}
    except DicomEditError as exc:
        db.rollback()
        raise HTTPException(400, str(exc)) from exc
    except Exception as exc:
        db.rollback()
        if backup_id:
            try:
                restore_dicom_batch(backup_id, APP_DATA_DIR / "dicom-backups", root)
            except Exception as restore_error:
                raise HTTPException(500, f"Edit failed and automatic rollback failed. Restore backup {backup_id}: {restore_error}") from exc
        raise HTTPException(500, "DICOM edit failed; source files were restored.") from exc


@app.post("/api/dicom/tags/restore/{backup_id}")
def restore_dicom_tags(backup_id: str, db: Session = Depends(get_db)):
    root = _configured_dicom_root(db)
    try:
        result = restore_dicom_batch(backup_id, APP_DATA_DIR / "dicom-backups", root)
        files = db.scalars(select(DicomFile).where(DicomFile.id.in_(result["file_ids"]))).all()
        if len(files) != result["restored"]:
            raise DicomEditError("Some restored files are no longer indexed; source files were restored but the index needs a rescan.")
        for item in files:
            path = Path(item.file_path)
            index_manager._index_file(db, path, path.stat(), item)
        db.commit()
        return result
    except DicomEditError as exc:
        db.rollback()
        raise HTTPException(400, str(exc)) from exc
    except Exception as exc:
        db.rollback()
        raise HTTPException(500, "Files were restored, but the index refresh failed. Run a rescan.") from exc


@app.get("/api/tags/catalog")
def available_tags(q: str = "", category: str = "", limit: int = Query(150, ge=1, le=500), db: Session = Depends(get_db)):
    return tag_catalog(db, q, category, limit)


@app.get("/api/tags/use-cases")
def tag_use_cases(): return {"items": USE_CASES}


@app.get("/api/search/export.csv")
def search_csv(q: str = "", db: Session = Depends(get_db)):
    files, _ = search_files(db, {"q": q, "page": 1, "page_size": 250})
    output = io.StringIO(); writer = csv.DictWriter(output, fieldnames=["id", "file_name", "patient_id", "study_date", "study_description", "modality", "series_description", "sop_uid", "parse_error"]); writer.writeheader()
    for item in files: writer.writerow({key: redact_file(item, settings_dict(db)).get(key) for key in writer.fieldnames})
    return StreamingResponse(iter([output.getvalue()]), media_type="text/csv", headers={"Content-Disposition": "attachment; filename=search-results.csv"})


@app.get("/api/search/export.json")
def search_json(q: str = "", db: Session = Depends(get_db)):
    files, _ = search_files(db, {"q": q, "page": 1, "page_size": 250})
    return Response(json.dumps([redact_file(item, settings_dict(db)) for item in files], indent=2), media_type="application/json", headers={"Content-Disposition": "attachment; filename=search-results.json"})


@app.get("/api/patients")
def patients(db: Session = Depends(get_db)):
    settings = settings_dict(db)
    rows = db.execute(select(DicomFile.patient_id, DicomFile.patient_name, func.count(DicomFile.id)).group_by(DicomFile.patient_id, DicomFile.patient_name).order_by(func.count(DicomFile.id).desc())).all()
    return [{"patient_id": safe_value("PatientID", pid, settings), "patient_name": safe_value("PatientName", name, settings), "file_count": count} for pid, name, count in rows]


@app.get("/api/studies")
def studies(patient_id: str | None = None, db: Session = Depends(get_db)):
    statement = select(DicomFile.study_uid, DicomFile.study_date, DicomFile.study_description, DicomFile.patient_id, func.count(DicomFile.id).label("file_count"), func.sum(case((DicomFile.parse_error.is_not(None), 1), else_=0)).label("error_count")).group_by(DicomFile.study_uid, DicomFile.study_date, DicomFile.study_description, DicomFile.patient_id)
    if patient_id: statement = statement.where(DicomFile.patient_id == patient_id)
    settings = settings_dict(db)
    return [
        {**dict(row._mapping), "patient_id": safe_value("PatientID", row.patient_id, settings)}
        for row in db.execute(statement.order_by(DicomFile.study_date.desc())).all()
    ]


@app.get("/api/series")
def series(study_uid: str | None = None, db: Session = Depends(get_db)):
    statement = select(DicomFile.series_uid, DicomFile.series_number, DicomFile.series_description, DicomFile.modality, DicomFile.study_uid, func.count(DicomFile.id).label("instance_count"), func.sum(case((DicomFile.parse_error.is_not(None), 1), else_=0)).label("error_count")).group_by(DicomFile.series_uid, DicomFile.series_number, DicomFile.series_description, DicomFile.modality, DicomFile.study_uid)
    if study_uid is not None:
        statement = statement.where(DicomFile.study_uid == study_uid if study_uid else DicomFile.study_uid.is_(None))
    return [dict(row._mapping) for row in db.execute(statement.order_by(DicomFile.series_number)).all()]


@app.get("/api/instances")
def instances(series_uid: str | None = None, db: Session = Depends(get_db)):
    statement = select(DicomFile)
    if series_uid is not None:
        statement = statement.where(DicomFile.series_uid == series_uid if series_uid else DicomFile.series_uid.is_(None))
    settings = settings_dict(db)
    return [redact_file(item, settings) for item in db.scalars(statement.order_by(DicomFile.instance_number, DicomFile.id).limit(1000)).all()]


# Individual files, tags, preview, and integrations
@app.get("/api/files/{file_id}")
def file_details(file_id: int, db: Session = Depends(get_db)):
    # The instance page needs the path for its explicit copy-path action. Keep it
    # out of list responses and exports, where directory names may contain PHI.
    return redact_file(file_or_404(db, file_id), settings_dict(db), include_path=True)


@app.get("/api/files/{file_id}/tags")
def file_tags(file_id: int, q: str = "", db: Session = Depends(get_db)):
    item = file_or_404(db, file_id, tags=True); settings = settings_dict(db); needle = q.lower()
    return [{"tag": tag.tag, "keyword": tag.keyword, "name": tag.name, "vr": tag.vr, "value": safe_value(tag.keyword, tag.value, settings), "is_private": tag.is_private, "is_sequence": tag.is_sequence, "parent_path": tag.parent_path} for tag in item.tags if not needle or needle in tag.tag.lower() or needle in tag.keyword.lower() or needle in tag.name.lower() or needle in tag.value.lower()]


@app.get("/api/files/{file_id}/raw-json")
def raw_json(file_id: int, db: Session = Depends(get_db)):
    item = file_or_404(db, file_id, tags=True); settings = settings_dict(db)
    return {"file": redact_file(item, settings), "tags": [{"tag": t.tag, "keyword": t.keyword, "name": t.name, "vr": t.vr, "value": safe_value(t.keyword, t.value, settings), "is_private": t.is_private, "is_sequence": t.is_sequence, "parent_path": t.parent_path} for t in item.tags]}


@app.get("/api/files/{file_id}/tags.csv")
def tags_csv(file_id: int, db: Session = Depends(get_db)):
    item = file_or_404(db, file_id, tags=True); settings = settings_dict(db); output = io.StringIO()
    writer = csv.DictWriter(output, fieldnames=["parent_path", "tag", "keyword", "name", "vr", "value", "is_private", "is_sequence"]); writer.writeheader()
    for tag in item.tags: writer.writerow({"parent_path": tag.parent_path, "tag": tag.tag, "keyword": tag.keyword, "name": tag.name, "vr": tag.vr, "value": safe_value(tag.keyword, tag.value, settings), "is_private": tag.is_private, "is_sequence": tag.is_sequence})
    return StreamingResponse(iter([output.getvalue()]), media_type="text/csv", headers={"Content-Disposition": f"attachment; filename=dicom-{file_id}-tags.csv"})


@app.get("/api/files/{file_id}/preview.png")
def preview(file_id: int, center: float | None = None, width: float | None = None, db: Session = Depends(get_db)):
    item = file_or_404(db, file_id)
    try: return Response(preview_png(Path(item.file_path), center, width), media_type="image/png")
    except PreviewError as exc: raise HTTPException(422, str(exc))


@app.get("/api/files/{file_id}/neighbors")
def neighbors(file_id: int, db: Session = Depends(get_db)):
    item = file_or_404(db, file_id)
    if not item.series_uid: return {"previous": None, "next": None}
    all_ids = db.scalars(select(DicomFile.id).where(DicomFile.series_uid == item.series_uid).order_by(DicomFile.instance_number, DicomFile.id)).all()
    position = all_ids.index(item.id); return {"previous": all_ids[position - 1] if position else None, "next": all_ids[position + 1] if position + 1 < len(all_ids) else None}


@app.post("/api/files/{file_id}/open-external-viewer")
def open_viewer(file_id: int, db: Session = Depends(get_db)):
    try: open_external_viewer(file_or_404(db, file_id).file_path, settings_dict(db)); return {"ok": True}
    except ValueError as exc: raise HTTPException(400, str(exc))


@app.post("/api/files/{file_id}/open-folder")
def open_folder(file_id: int, db: Session = Depends(get_db)):
    try: open_containing_folder(file_or_404(db, file_id).file_path); return {"ok": True}
    except ValueError as exc: raise HTTPException(400, str(exc))


@app.post("/api/compare")
def compare(request: CompareRequest, db: Session = Depends(get_db)):
    return {"items": compare_files(file_or_404(db, request.file_a_id, tags=True), file_or_404(db, request.file_b_id, tags=True))}


@app.post("/api/claude/generate-script")
def claude_script(request: ClaudeScriptRequest, db: Session = Depends(get_db)):
    files = [file_or_404(db, file_id) for file_id in request.file_ids]
    try: return {"script": generate_script(request.request, files, request.include_metadata, settings_dict(db))}
    except ValueError as exc: raise HTTPException(400, str(exc))
