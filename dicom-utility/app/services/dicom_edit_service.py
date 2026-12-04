from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import tempfile
import uuid
from pathlib import Path
from typing import Literal

import pydicom
from pydicom.config import RAISE
from pydicom.dataelem import DataElement, validate_value
from pydicom.datadict import dictionary_VR, dictionary_keyword, tag_for_keyword
from pydicom.tag import BaseTag, Tag


class DicomEditError(ValueError):
    pass


EditOperation = Literal["add", "update", "set", "remove"]
_PROTECTED_KEYWORDS = {
    "SOPClassUID", "SOPInstanceUID", "StudyInstanceUID", "SeriesInstanceUID",
    "FrameOfReferenceUID", "TransferSyntaxUID", "ImplementationClassUID",
    "SpecificCharacterSet", "MediaStorageSOPClassUID", "MediaStorageSOPInstanceUID",
}
_PROTECTED_TAGS = {Tag(value) for value in (0x7FE00001, 0x7FE00002, 0x7FE00008, 0x7FE00009, 0x7FE00010)}


def _within(path: Path, root: Path) -> bool:
    try:
        path.relative_to(root)
        return True
    except ValueError:
        return False


def _safe_path(value: str | Path, root: Path) -> Path:
    try:
        resolved = Path(value).expanduser().resolve(strict=True)
    except OSError as exc:
        raise DicomEditError(f"DICOM file is unavailable: {value}") from exc
    if not resolved.is_file() or not _within(resolved, root):
        raise DicomEditError("The selected file is outside the configured DICOM root.")
    return resolved


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for block in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _pixel_digest(dataset) -> str | None:
    pixel_data = dataset.get("PixelData")
    if pixel_data is None:
        return None
    return hashlib.sha256(pixel_data).hexdigest()


def resolve_edit_tag(identifier: str, requested_vr: str | None = None) -> tuple[BaseTag, str, str]:
    value = identifier.strip()
    normalized = value.strip("() ").replace(",", "").replace(" ", "")
    try:
        if re.fullmatch(r"[0-9A-Fa-f]{8}", normalized):
            tag = Tag(int(normalized, 16))
        else:
            tag_value = tag_for_keyword(value)
            if tag_value is None:
                raise DicomEditError(f"Unknown DICOM tag keyword or number: {identifier}")
            tag = Tag(tag_value)
        keyword = dictionary_keyword(tag)
        vr = dictionary_VR(tag)
    except (KeyError, ValueError, TypeError) as exc:
        if isinstance(exc, DicomEditError):
            raise
        raise DicomEditError(f"Could not resolve DICOM tag: {identifier}") from exc

    if tag.is_private:
        raise DicomEditError("Private tags are not supported by this editor.")
    if tag.group == 0x0002 or tag.element == 0x0000:
        raise DicomEditError("File-meta and group-length tags cannot be edited here.")
    if tag in _PROTECTED_TAGS or keyword in _PROTECTED_KEYWORDS:
        raise DicomEditError(f"{keyword or tag} is protected because it identifies the DICOM object or encoding.")
    if not keyword:
        raise DicomEditError("Only standard DICOM dictionary tags are supported.")
    if vr == "SQ":
        raise DicomEditError("Sequence tags are not supported by this editor.")
    if " or " in vr or vr in {"UN", "NONE"}:
        raise DicomEditError(f"Tag {keyword} has an ambiguous or unsupported value representation ({vr}).")
    if requested_vr and requested_vr.upper() != vr:
        raise DicomEditError(f"{keyword} uses VR {vr}, not {requested_vr.upper()}.")
    return tag, vr, keyword


def _validate_operation(dataset, operation: EditOperation, tag: BaseTag, vr: str, value: str | None):
    present = tag in dataset
    if operation == "add" and present:
        raise DicomEditError(f"{dictionary_keyword(tag)} already exists in one of the selected files.")
    if operation in {"update", "remove"} and not present:
        raise DicomEditError(f"{dictionary_keyword(tag)} is missing from one of the selected files.")
    if operation == "remove":
        return None
    if value is None or not value.strip():
        raise DicomEditError("Enter a value for add or update.")
    raw_value: str | list[str] = value.split("\\") if "\\" in value else value
    try:
        element = DataElement(tag, vr, raw_value)
        validate_value(vr, element.value, RAISE)
    except Exception as exc:
        raise DicomEditError(f"Value is not valid for {dictionary_keyword(tag)} ({vr}): {exc}") from exc
    return element.value


def _load_dataset(path: Path):
    try:
        dataset = pydicom.dcmread(str(path), force=True)
    except Exception as exc:
        raise DicomEditError(f"Could not read DICOM file {path.name}: {exc}") from exc
    if not dataset.file_meta or not getattr(dataset.file_meta, "TransferSyntaxUID", None):
        raise DicomEditError(f"Could not read DICOM file {path.name}: missing transfer syntax in file meta; editing is disabled.")
    return dataset


def _write_manifest(batch_dir: Path, manifest: dict) -> None:
    temporary = batch_dir / "manifest.json.tmp"
    temporary.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    os.replace(temporary, batch_dir / "manifest.json")


def _restore_records(records: list[dict], batch_dir: Path, root: Path) -> None:
    replacements: list[tuple[Path, Path, Path]] = []
    rollback_dir = batch_dir / "rollback"
    rollback_dir.mkdir(exist_ok=True)
    try:
        for index, record in enumerate(records):
            source = _safe_path(record["source_path"], root)
            backup = (batch_dir / record["backup_file"]).resolve(strict=True)
            if not _within(backup, batch_dir.resolve()):
                raise DicomEditError("Backup path is outside its backup batch.")
            if _sha256_file(backup) != record["original_sha256"]:
                raise DicomEditError("Backup verification failed; no source files were restored.")
            rollback = rollback_dir / f"{index:04d}.current"
            shutil.copy2(source, rollback)
            descriptor, temporary_name = tempfile.mkstemp(prefix=".dicom-insight-restore-", dir=source.parent)
            os.close(descriptor)
            temporary = Path(temporary_name)
            shutil.copy2(backup, temporary)
            replacements.append((source, temporary, rollback))
        replaced: list[tuple[Path, Path]] = []
        try:
            for source, temporary, rollback in replacements:
                os.replace(temporary, source)
                replaced.append((source, rollback))
        except Exception:
            for source, rollback in reversed(replaced):
                descriptor, temporary_name = tempfile.mkstemp(prefix=".dicom-insight-rollback-", dir=source.parent)
                os.close(descriptor)
                shutil.copy2(rollback, temporary_name)
                os.replace(temporary_name, source)
            raise
    finally:
        for _, temporary, _ in replacements:
            temporary.unlink(missing_ok=True)


def edit_dicom_batch(
    targets: list[tuple[int, str | Path, str | None]],
    operation: EditOperation,
    identifier: str,
    value: str | None,
    backup_root: str | Path,
    allowed_root: str | Path,
    requested_vr: str | None = None,
) -> dict:
    if not targets or len(targets) > 100:
        raise DicomEditError("Select between 1 and 100 DICOM files.")
    root = Path(allowed_root).expanduser().resolve(strict=True)
    backups = Path(backup_root).expanduser().resolve()
    if _within(backups, root):
        raise DicomEditError("Backups must be stored outside the configured DICOM root.")

    tag, vr, keyword = resolve_edit_tag(identifier, requested_vr)
    unique_targets: list[tuple[int, Path, str | None]] = []
    seen_paths: set[Path] = set()
    for file_id, path_value, expected_hash in targets:
        path = _safe_path(path_value, root)
        if path in seen_paths:
            raise DicomEditError("The selected results contain the same source file more than once.")
        seen_paths.add(path)
        if expected_hash and _sha256_file(path) != expected_hash:
            raise DicomEditError(f"{path.name} changed since indexing; re-index before editing.")
        dataset = _load_dataset(path)
        _validate_operation(dataset, operation, tag, vr, value)
        unique_targets.append((file_id, path, _pixel_digest(dataset)))
        del dataset

    backups.mkdir(parents=True, exist_ok=True)
    backups = backups.resolve(strict=True)
    if _within(backups, root):
        raise DicomEditError("Backups must be stored outside the configured DICOM root.")
    batch_id = uuid.uuid4().hex
    batch_dir = backups / batch_id
    batch_dir.mkdir()
    records = []
    for index, (file_id, path, _) in enumerate(unique_targets):
        backup_name = f"{index:04d}-{file_id}.dcm"
        backup_path = batch_dir / backup_name
        shutil.copy2(path, backup_path)
        records.append({
            "file_id": file_id,
            "source_path": str(path),
            "backup_file": backup_name,
            "original_sha256": _sha256_file(backup_path),
        })

    manifest = {
        "id": batch_id,
        "status": "prepared",
        "operation": operation,
        "tag": str(tag),
        "keyword": keyword,
        "vr": vr,
        "records": records,
    }
    _write_manifest(batch_dir, manifest)

    temporary_paths: list[Path] = []
    replaced = False
    try:
        for _, path, pixel_hash in unique_targets:
            dataset = _load_dataset(path)
            if operation == "remove":
                del dataset[tag]
            elif operation == "add":
                dataset.add_new(tag, vr, _validate_operation(dataset, operation, tag, vr, value))
            elif operation == "set":
                normalized_value = _validate_operation(dataset, operation, tag, vr, value)
                if tag in dataset:
                    dataset[tag].value = normalized_value
                else:
                    dataset.add_new(tag, vr, normalized_value)
            else:
                dataset[tag].value = _validate_operation(dataset, operation, tag, vr, value)

            descriptor, temporary_name = tempfile.mkstemp(prefix=".dicom-insight-edit-", suffix=".tmp", dir=path.parent)
            os.close(descriptor)
            temporary = Path(temporary_name)
            temporary_paths.append(temporary)
            dataset.save_as(str(temporary), enforce_file_format=True)
            del dataset

            verified = _load_dataset(temporary)
            if str(verified.file_meta.TransferSyntaxUID) != str(pydicom.dcmread(str(path), stop_before_pixels=True, force=True).file_meta.TransferSyntaxUID):
                raise DicomEditError(f"Transfer syntax changed while writing {path.name}.")
            if _pixel_digest(verified) != pixel_hash:
                raise DicomEditError(f"Pixel data changed while writing {path.name}; the original was not replaced.")
            if operation == "remove" and tag in verified:
                raise DicomEditError(f"Could not remove {keyword} from {path.name}.")
            if operation in {"add", "update", "set"} and (tag not in verified or verified[tag].VR != vr):
                raise DicomEditError(f"Could not verify {keyword} in {path.name}.")
            del verified

        replaced_files: list[tuple[Path, Path]] = []
        try:
            for (_, path, _), temporary, record in zip(unique_targets, temporary_paths, records):
                if _sha256_file(path) != record["original_sha256"]:
                    raise DicomEditError(f"{path.name} changed during the edit; the source file was not replaced.")
                os.replace(temporary, path)
                replaced_files.append((path, batch_dir / record["backup_file"]))
            replaced = True
        except Exception:
            for path, backup_path in reversed(replaced_files):
                descriptor, rollback_name = tempfile.mkstemp(prefix=".dicom-insight-rollback-", dir=path.parent)
                os.close(descriptor)
                shutil.copy2(backup_path, rollback_name)
                os.replace(rollback_name, path)
            raise

        manifest["status"] = "applied"
        _write_manifest(batch_dir, manifest)
        return {"backup_id": batch_id, "updated": len(records), "tag": str(tag), "keyword": keyword, "vr": vr}
    except Exception:
        if replaced:
            _restore_records(records, batch_dir, root)
        raise
    finally:
        for temporary in temporary_paths:
            temporary.unlink(missing_ok=True)


def restore_dicom_batch(backup_id: str, backup_root: str | Path, allowed_root: str | Path) -> dict:
    try:
        batch_uuid = uuid.UUID(hex=backup_id).hex
    except (ValueError, AttributeError) as exc:
        raise DicomEditError("Invalid backup ID.") from exc
    root = Path(allowed_root).expanduser().resolve(strict=True)
    backup_base = Path(backup_root).expanduser().resolve(strict=True)
    batch_dir = (backup_base / batch_uuid).resolve(strict=True)
    if not _within(batch_dir, backup_base):
        raise DicomEditError("Backup batch is outside the backup store.")
    try:
        manifest = json.loads((batch_dir / "manifest.json").read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise DicomEditError("Backup manifest is missing or unreadable.") from exc
    records = manifest.get("records")
    if not isinstance(records, list) or not records:
        raise DicomEditError("Backup manifest contains no files.")
    _restore_records(records, batch_dir, root)
    manifest["status"] = "restored"
    _write_manifest(batch_dir, manifest)
    return {
        "restored": len(records),
        "backup_id": batch_uuid,
        "tag": manifest.get("keyword", ""),
        "file_ids": [record["file_id"] for record in records],
    }
