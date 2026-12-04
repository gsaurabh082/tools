"""Job runner around the existing DICOM scan scripts (they stay usable from the command line).

A scan walks the chosen root once. For every folder that directly contains .dcm files it runs both
existing analyses - the per-study acquisition-duration availability report and the per-scanner
category roll-up - so progress is reported per folder and files are read once per analysis.
Everything is read-only unless the caller asks for report files to be written, as the scripts do.
"""

from __future__ import annotations

import csv
import importlib.util
import io
import json
import os
import threading
import time
import uuid
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = Path(os.getenv("SCANWEB_DATA_DIR", ROOT / ".scanweb"))
MAX_KEPT = 30


def _load_script(name: str):
    spec = importlib.util.spec_from_file_location(f"dicomscan_{name}", ROOT / f"{name}.py")
    module = importlib.util.module_from_spec(spec)  # type: ignore[arg-type]
    spec.loader.exec_module(module)  # type: ignore[union-attr]
    return module


acquisition = _load_script("dicom_acquisition_duration_report")
category = _load_script("dicom_category_insight_report")


@dataclass
class Job:
    id: str
    kind: str                       # "scan" | "find"
    root: str
    params: dict = field(default_factory=dict)
    status: str = "queued"          # queued | running | done | failed | cancelled
    started: float = field(default_factory=time.time)
    finished: float | None = None
    error: str = ""
    folders_total: int = 0
    folders_done: int = 0
    files_done: int = 0
    current: str = ""
    studies: list[dict] = field(default_factory=list)
    categories: list[dict] = field(default_factory=list)
    category_md: str = ""
    category_rows: list[dict] = field(default_factory=list)
    matches: list[dict] = field(default_factory=list)
    written: list[str] = field(default_factory=list)
    cancel: bool = False

    def summary(self) -> dict[str, Any]:
        series = sum(len(s["series"]) for s in self.studies)
        return {
            "id": self.id, "kind": self.kind, "root": self.root, "params": self.params, "status": self.status,
            "started": self.started, "finished": self.finished, "error": self.error,
            "foldersTotal": self.folders_total, "foldersDone": self.folders_done, "filesDone": self.files_done,
            "current": self.current, "studies": len(self.studies), "series": series,
            "categories": len(self.categories), "matches": len(self.matches), "written": self.written,
        }

    def full(self) -> dict[str, Any]:
        return {**self.summary(), "studyReports": self.studies, "categoryReports": self.categories,
                "categoryMarkdown": self.category_md, "categoryRows": self.category_rows, "matchList": self.matches}


_JOBS: dict[str, Job] = {}
_LOCK = threading.Lock()


def _validate_root(path: str) -> Path:
    candidate = Path(path.strip().strip('"')).expanduser()
    if not path.strip():
        raise ValueError("Enter a folder path.")
    if not candidate.exists():
        raise ValueError(f"Folder not found: {candidate}")
    if not candidate.is_dir():
        raise ValueError(f"Not a folder: {candidate}")
    return candidate.resolve()


def start_scan(root: str, *, write_reports: bool = False) -> Job:
    folder = _validate_root(root)
    job = Job(id=uuid.uuid4().hex[:12], kind="scan", root=str(folder), params={"writeReports": write_reports})
    _register(job)
    threading.Thread(target=_run_scan, args=(job,), daemon=True, name=f"scan-{job.id}").start()
    return job


def start_find(root: str, study_uid: str) -> Job:
    folder = _validate_root(root)
    uid = study_uid.strip()
    if not uid or len(uid) > 128 or not all(c.isdigit() or c == "." for c in uid):
        raise ValueError("Enter a StudyInstanceUID (digits and dots, e.g. 1.2.840.113619...).")
    job = Job(id=uuid.uuid4().hex[:12], kind="find", root=str(folder), params={"studyUid": uid})
    _register(job)
    threading.Thread(target=_run_find, args=(job,), daemon=True, name=f"find-{job.id}").start()
    return job


def _register(job: Job) -> None:
    with _LOCK:
        _JOBS[job.id] = job
        for old in sorted(_JOBS.values(), key=lambda j: j.started)[:-MAX_KEPT]:
            _JOBS.pop(old.id, None)


def get(job_id: str) -> Job | None:
    with _LOCK:
        job = _JOBS.get(job_id)
    if job is None:
        path = DATA_DIR / "jobs" / f"{job_id}.json"
        if path.is_file():
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                job = Job(id=data["id"], kind=data["kind"], root=data["root"], params=data.get("params", {}),
                          status=data["status"], started=data["started"], finished=data.get("finished"),
                          error=data.get("error", ""), folders_total=data["foldersTotal"],
                          folders_done=data["foldersDone"], files_done=data.get("filesDone", 0),
                          studies=data["studyReports"], categories=data["categoryReports"],
                          category_md=data["categoryMarkdown"], category_rows=data["categoryRows"],
                          matches=data["matchList"], written=data.get("written", []))
            except (OSError, ValueError, KeyError):
                return None
    return job


def recent(limit: int = 15) -> list[dict]:
    seen: dict[str, dict] = {}
    with _LOCK:
        for job in _JOBS.values():
            seen[job.id] = job.summary()
    jobs_dir = DATA_DIR / "jobs"
    if jobs_dir.is_dir():
        for path in sorted(jobs_dir.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True)[:MAX_KEPT]:
            if path.stem in seen:
                continue
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                data.pop("studyReports", None), data.pop("categoryReports", None)
                data.pop("categoryMarkdown", None), data.pop("categoryRows", None), data.pop("matchList", None)
                seen[data["id"]] = data
            except (OSError, ValueError, KeyError):
                continue
    return sorted(seen.values(), key=lambda s: s["started"], reverse=True)[:limit]


def cancel(job_id: str) -> bool:
    job = get(job_id)
    if job is None or job.status not in ("queued", "running"):
        return False
    job.cancel = True
    return True


def _persist(job: Job) -> None:
    try:
        folder = DATA_DIR / "jobs"
        folder.mkdir(parents=True, exist_ok=True)
        (folder / f"{job.id}.json").write_text(json.dumps(job.full()), encoding="utf-8")
        for old in sorted(folder.glob("*.json"), key=lambda p: p.stat().st_mtime)[:-MAX_KEPT]:
            old.unlink(missing_ok=True)
    except OSError:
        pass


def _run_scan(job: Job) -> None:
    job.status = "running"
    try:
        folders = acquisition.find_dataset_folders(job.root)
        job.folders_total = len(folders)
        categories: defaultdict = defaultdict(list)
        for folder in folders:
            if job.cancel:
                job.status = "cancelled"
                break
            job.current = folder
            report = acquisition.analyze_folder(folder)
            job.studies.append(report)
            job.files_done += report["num_dcm_files"]
            category.scan_dir(folder, os.listdir(folder), categories)
            if job.params.get("writeReports"):
                json_path, txt_path = acquisition.write_report(folder, report)
                job.written.extend([json_path, txt_path])
            job.folders_done += 1
        job.categories = [
            {"manufacturer": m, "model": model, "modality": mod, "series": series}
            for (m, model, mod), series in sorted(categories.items())
        ]
        if categories:
            job.category_md, job.category_rows = category.build_report(categories)
            if job.params.get("writeReports"):
                md_path = os.path.join(job.root, "ACQUISITION_DURATION_CATEGORY_INSIGHT.md")
                csv_path = os.path.join(job.root, "ACQUISITION_DURATION_CATEGORY_INSIGHT.csv")
                Path(md_path).write_text(job.category_md, encoding="utf-8")
                Path(csv_path).write_text(rows_to_csv(job.category_rows, ["Manufacturer", "Model", "Modality", "Tag", "Present", "UsedFor"]), encoding="utf-8", newline="")
                job.written.extend([md_path, csv_path])
        if job.status != "cancelled":
            job.status = "done"
    except Exception as error:  # noqa: BLE001 - surface any failure to the UI instead of dying silently
        job.status = "failed"
        job.error = f"{type(error).__name__}: {error}"
    finally:
        job.finished = time.time()
        job.current = ""
        _persist(job)


def _run_find(job: Job) -> None:
    """Raw byte search for the UID in each file's first MB, like find_study_folder.sh, regardless of extension."""
    job.status = "running"
    needle = job.params["studyUid"].encode("ascii")
    hits: dict[str, int] = {}
    try:
        for dirpath, _dirs, files in os.walk(job.root):
            if job.cancel:
                job.status = "cancelled"
                break
            job.current = dirpath
            job.folders_done += 1
            for name in files:
                job.files_done += 1
                try:
                    with open(os.path.join(dirpath, name), "rb") as handle:
                        if needle in handle.read(1_048_576):
                            hits[dirpath] = hits.get(dirpath, 0) + 1
                except OSError:
                    continue
        job.matches = [{"folder": folder, "files": count} for folder, count in sorted(hits.items())]
        if job.status != "cancelled":
            job.status = "done"
    except Exception as error:  # noqa: BLE001
        job.status = "failed"
        job.error = f"{type(error).__name__}: {error}"
    finally:
        job.finished = time.time()
        job.current = ""
        _persist(job)


def rows_to_csv(rows: list[dict], fields: list[str]) -> str:
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=fields, extrasaction="ignore", lineterminator="\r\n")
    writer.writeheader()
    writer.writerows(rows)
    return buffer.getvalue()


def studies_csv(job: Job) -> str:
    rows = []
    for study in job.studies:
        for series in study["series"]:
            availability = series["TagAvailability_usedByAcquisitionDurationFeature"]
            rows.append({
                "Folder": study["folder"], "SeriesInstanceUID": series["SeriesInstanceUID"],
                "Modality": series["Modality"], "Manufacturer": series["Manufacturer"],
                "Model": series["ManufacturerModelName"], "SeriesDescription": series["SeriesDescription"],
                "Instances": series["NumInstances"],
                "AcquisitionTimestampSource": series["AcquisitionTimestampSource_asUsedByCapture"],
                **{key: value for key, value in availability.items()},
            })
    fields = ["Folder", "SeriesInstanceUID", "Modality", "Manufacturer", "Model", "SeriesDescription", "Instances",
              "AcquisitionTimestampSource", "AcquisitionDateTime", "AcquisitionDate", "AcquisitionTime", "ExposureTime",
              "XRayTubeCurrent", "KVP", "ActualFrameDuration", "DurationOfXrayOn", "GehcPetAcquisitionDuration",
              "RadiopharmaceuticalStartDateTime", "RadiopharmaceuticalStartTime"]
    return rows_to_csv(rows, fields)


def list_directories(path: str) -> dict[str, Any]:
    """Folder picker support: sub-folders of `path` (drives when empty). Directories only, never files."""
    if not path.strip():
        drives = [f"{letter}:/" for letter in "ABCDEFGHIJKLMNOPQRSTUVWXYZ" if os.path.isdir(f"{letter}:/")]
        home = str(Path.home())
        return {"path": "", "parent": None, "entries": [{"name": d, "path": d} for d in drives],
                "shortcuts": [{"name": "Home", "path": home}, {"name": "Downloads", "path": str(Path.home() / "Downloads")}]}
    folder = _validate_root(path)
    entries = []
    try:
        for entry in sorted(os.scandir(folder), key=lambda e: e.name.lower()):
            if entry.is_dir(follow_symlinks=False) and not entry.name.startswith("."):
                entries.append({"name": entry.name, "path": str(Path(entry.path))})
    except PermissionError:
        raise ValueError("Access denied to that folder.") from None
    parent = str(folder.parent) if folder.parent != folder else ""
    dcm = sum(1 for e in os.scandir(folder) if e.is_file() and e.name.lower().endswith(".dcm"))
    return {"path": str(folder), "parent": parent, "entries": entries, "dcmHere": dcm}
