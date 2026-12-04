from __future__ import annotations

import hashlib
import os
import shutil
import stat
import uuid
from pathlib import Path

from sqlalchemy.orm import Session

from ..models import DicomFile
from .search_service import search_files

MAX_DATASET_FILES = 20_000


class DatasetPrepareError(ValueError):
    pass


def _remove_staging(path: Path) -> None:
    def make_writable_and_retry(function, failing_path, _error):
        os.chmod(failing_path, stat.S_IWRITE)
        function(failing_path)

    shutil.rmtree(path, onerror=make_writable_and_retry)


def _within(path: Path, root: Path) -> bool:
    try:
        path.relative_to(root)
        return True
    except ValueError:
        return False


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _destination_path(value: str, source_root: Path) -> Path:
    requested = Path(value).expanduser()
    if not requested.is_absolute() or requested.name in {"", ".", ".."}:
        raise DatasetPrepareError("Choose an absolute path for a new output folder.")
    try:
        parent = requested.parent.resolve(strict=True)
    except OSError as exc:
        raise DatasetPrepareError("The output folder's parent must already exist and be accessible.") from exc
    if not parent.is_dir():
        raise DatasetPrepareError("The output folder's parent must be an existing folder.")
    destination = parent / requested.name
    if destination.exists() or destination.is_symlink():
        raise DatasetPrepareError("That output folder already exists. Choose a new folder name to prevent overwriting data.")
    if _within(destination, source_root) or _within(source_root, destination):
        raise DatasetPrepareError("Choose an output folder outside the indexed DICOM root and its parent folders.")
    return destination


def copy_filtered_dataset(
    db: Session,
    source_root_value: str | Path,
    destination_value: str,
    criteria: dict,
) -> dict:
    try:
        source_root = Path(source_root_value).expanduser().resolve(strict=True)
    except OSError as exc:
        raise DatasetPrepareError("The configured DICOM root folder is unavailable.") from exc
    if not source_root.is_dir():
        raise DatasetPrepareError("The configured DICOM root is not a folder.")

    destination = _destination_path(destination_value, source_root)
    query = {**criteria, "valid_only": True, "page": 1, "page_size": MAX_DATASET_FILES}
    files, matched = search_files(db, query)
    if matched == 0:
        raise DatasetPrepareError("No valid DICOM files match these filters.")
    if matched > MAX_DATASET_FILES:
        raise DatasetPrepareError(f"This selection contains {matched:,} files. Refine the filters to 20,000 files or fewer.")
    if len(files) != matched:
        raise DatasetPrepareError("The indexed results changed during preview. Preview the filters again before copying.")

    staging = destination.parent / f".{destination.name}.dicom-insight-{uuid.uuid4().hex}.tmp"
    try:
        staging.mkdir()
    except OSError as exc:
        raise DatasetPrepareError("The output parent folder is not writable or has insufficient space.") from exc
    copied = 0
    seen_targets: set[str] = set()
    try:
        for item in files:
            relative_key = _copy_one(item, source_root, staging)
            if relative_key in seen_targets:
                raise DatasetPrepareError("Multiple indexed files resolve to the same relative path. No output folder was kept.")
            seen_targets.add(relative_key)
            copied += 1
        if copied != matched:
            raise DatasetPrepareError("The indexed results changed during copy. No output folder was kept; preview the filters again.")
        # os.rename fails if another process created the destination meanwhile.
        os.rename(staging, destination)
    except Exception as exc:
        try:
            _remove_staging(staging)
        except OSError as cleanup_error:
            raise DatasetPrepareError(
                f"Copy failed and temporary cleanup was incomplete. Remove the hidden temporary folder for {destination.name} before retrying."
            ) from cleanup_error
        if isinstance(exc, DatasetPrepareError):
            raise
        raise DatasetPrepareError("Copy failed. The incomplete output was removed; check the source files and available disk space.") from exc

    return {"copied": copied, "folder_name": destination.name, "structure_preserved": True}


def _copy_one(item: DicomFile, root: Path, staging: Path) -> str:
    if not item.file_hash:
        raise DatasetPrepareError("A matched file has no integrity hash. Re-index the source folder before preparing a dataset.")
    try:
        source = Path(item.file_path).resolve(strict=True)
        if not source.is_file() or not _within(source, root):
            raise DatasetPrepareError("A matched source file is unavailable or outside the configured DICOM root.")
        relative = source.relative_to(root)
        target = staging / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target)
        if _sha256(target) != item.file_hash:
            raise DatasetPrepareError("A matched source file changed since indexing. The incomplete output was removed; re-index and preview again.")
        return os.path.normcase(str(relative))
    except DatasetPrepareError:
        raise
    except OSError as exc:
        raise DatasetPrepareError("A matched source file could not be read or copied. The incomplete output was removed.") from exc
