from __future__ import annotations

from sqlalchemy.orm import Session

from ..config import DEFAULT_SETTINGS
from ..models import AppSetting

PHI_KEYWORDS = {"PatientName", "PatientID", "PatientBirthDate", "PatientSex", "ReferringPhysicianName"}


def settings_dict(db: Session) -> dict[str, str]:
    values = DEFAULT_SETTINGS.copy()
    values.update({row.key: row.value for row in db.query(AppSetting).all()})
    return values


def bool_setting(settings: dict[str, str], key: str) -> bool:
    return settings.get(key, "false").strip().lower() in {"1", "true", "yes", "on"}


def mask(value: object, visible: int = 2) -> str:
    text = str(value or "")
    if not text:
        return ""
    return f"{'*' * max(3, len(text) - visible)}{text[-visible:]}" if len(text) > visible else "***"


def safe_value(keyword: str, value: object, settings: dict[str, str]) -> object:
    if keyword == "PatientName" and bool_setting(settings, "mask_patient_name"):
        return mask(value)
    if keyword == "PatientID" and bool_setting(settings, "mask_patient_id"):
        return mask(value)
    return value


def redact_file(file, settings: dict[str, str], *, include_path: bool = False) -> dict:
    result = {
        "id": file.id, "file_name": file.file_name,
        "file_size": file.file_size, "modified_time": file.modified_time,
        "is_valid_dicom": file.is_valid_dicom, "has_pixel_data": file.has_pixel_data,
        "parse_error": file.parse_error, "patient_name": safe_value("PatientName", file.patient_name, settings),
        "patient_id": safe_value("PatientID", file.patient_id, settings), "study_uid": file.study_uid,
        "study_date": file.study_date, "study_description": file.study_description,
        "accession_number": file.accession_number, "series_uid": file.series_uid,
        "series_number": file.series_number, "series_description": file.series_description,
        "modality": file.modality, "manufacturer": file.manufacturer, "protocol_name": file.protocol_name,
        "body_part": file.body_part, "sop_uid": file.sop_uid, "sop_class_uid": file.sop_class_uid,
        "instance_number": file.instance_number, "rows": file.rows, "columns": file.columns,
        "created_at": file.created_at.isoformat() if file.created_at else None,
        "updated_at": file.updated_at.isoformat() if file.updated_at else None,
    }
    if include_path:
        result["file_path"] = file.file_path
    return result
