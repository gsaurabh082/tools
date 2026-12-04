from __future__ import annotations

import hashlib
import threading
from datetime import datetime
from pathlib import Path

from pydicom.misc import is_dicom
from sqlalchemy.orm import Session

from ..database import SessionLocal
from ..models import DicomFile, DicomTag, IndexJob
from .dicom_reader import read_metadata

KNOWN_DICOM_EXTENSIONS = {".dcm", ".dicom", ".ima"}


def is_dicom_candidate(path: Path) -> bool:
    """Recognize standard and vendor-named DICOM files without parsing all files."""
    if path.suffix.lower() in KNOWN_DICOM_EXTENSIONS or not path.suffix:
        return True
    try:
        return is_dicom(str(path))
    except OSError:
        return False


class IndexManager:
    def __init__(self):
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._lock = threading.Lock()

    def start(self, root: str) -> IndexJob:
        path = Path(root).expanduser().resolve()
        if not path.is_dir():
            raise ValueError("The configured DICOM root folder does not exist or is not a folder.")
        with self._lock:
            if self._thread and self._thread.is_alive():
                raise RuntimeError("An indexing job is already running.")
            db = SessionLocal()
            try:
                job = IndexJob(status="running", root_path=str(path), started_at=datetime.utcnow())
                db.add(job); db.commit(); db.refresh(job)
                job_id = job.id
            finally:
                db.close()
            self._stop.clear()
            self._thread = threading.Thread(target=self._run, args=(job_id, path), daemon=True, name="dicom-indexer")
            self._thread.start()
            return job

    def stop(self) -> bool:
        if not self._thread or not self._thread.is_alive():
            return False
        self._stop.set()
        return True

    @staticmethod
    def _hash(path: Path) -> str:
        digest = hashlib.sha256()
        with path.open("rb") as source:
            for block in iter(lambda: source.read(1024 * 1024), b""):
                digest.update(block)
        return digest.hexdigest()

    def _run(self, job_id: int, root: Path) -> None:
        db = SessionLocal()
        try:
            job = db.get(IndexJob, job_id)
            for path in root.rglob("*"):
                if self._stop.is_set():
                    job.status = "stopped"; job.message = "Stopped by user."; break
                if not path.is_file():
                    continue
                if not is_dicom_candidate(path):
                    continue
                try:
                    stat = path.stat()
                    current = db.query(DicomFile).filter_by(file_path=str(path)).one_or_none()
                    # Do not modify the job before this read or before hashing/parsing;
                    # SQLAlchemy would flush it and hold SQLite's write lock while the
                    # slow file I/O is still in progress.
                    job.scanned += 1
                    if current and current.file_size == stat.st_size and current.modified_time == stat.st_mtime:
                        job.indexed += 1
                    else:
                        self._index_file(db, path, stat, current)
                        job.indexed += 1
                except Exception as exc:
                    job.errors += 1
                    try:
                        self._record_failure(db, path, str(exc))
                    except Exception:
                        db.rollback()
                if job.scanned % 25 == 0:
                    db.commit()
            if job.status == "running":
                job.status = "completed"; job.message = "Indexing completed."
            job.ended_at = datetime.utcnow()
            db.commit()
        except Exception as exc:
            db.rollback()
            job = db.get(IndexJob, job_id)
            if job:
                job.status = "failed"; job.message = f"Indexer error: {exc}"; job.ended_at = datetime.utcnow(); db.commit()
        finally:
            db.close()

    def _index_file(self, db: Session, path: Path, stat, current: DicomFile | None) -> None:
        metadata, tags = read_metadata(path)
        file = current or DicomFile(file_path=str(path), file_name=path.name)
        file.file_name = path.name; file.file_size = stat.st_size; file.modified_time = stat.st_mtime
        file.file_hash = self._hash(path); file.is_valid_dicom = True; file.parse_error = None
        for key, value in metadata.items():
            if key != "full_json": setattr(file, key, value)
        file.full_json = metadata["full_json"]
        if not current: db.add(file); db.flush()
        else: db.query(DicomTag).filter_by(file_id=file.id).delete()
        db.add_all([DicomTag(file_id=file.id, tag=item["tag"], keyword=item["keyword"], name=item["name"], vr=item["vr"], value=item["value"], value_normalized=item["value"].lower(), is_private=item["is_private"], is_sequence=item["is_sequence"], parent_path=item["parent_path"]) for item in tags])

    def _record_failure(self, db: Session, path: Path, error: str) -> None:
        stat = path.stat()
        existing = db.query(DicomFile).filter_by(file_path=str(path)).one_or_none()
        file = existing or DicomFile(file_path=str(path), file_name=path.name)
        if existing:
            db.query(DicomTag).filter_by(file_id=file.id).delete()
        file.file_name = path.name; file.file_size = stat.st_size; file.modified_time = stat.st_mtime
        file.file_hash = None
        file.is_valid_dicom = False; file.has_pixel_data = False; file.parse_error = error[:4000]
        # Do not leave searchable metadata from a prior successful parse attached
        # to a file that can no longer be read.
        for field in (
            "patient_name", "patient_id", "study_uid", "study_date", "study_description",
            "accession_number", "series_uid", "series_number", "series_description",
            "modality", "manufacturer", "protocol_name", "body_part", "sop_uid",
            "sop_class_uid", "instance_number", "rows", "columns", "full_json",
        ):
            setattr(file, field, None)
        db.add(file)
