from __future__ import annotations

import base64
import json
from pathlib import Path
from typing import Any

import pydicom
from pydicom.dataset import Dataset
from pydicom.sequence import Sequence


def tag_id(element) -> str:
    return f"{element.tag.group:04X},{element.tag.element:04X}"


def stringify(value: Any, limit: int = 20_000) -> str:
    if value is None:
        return ""
    if isinstance(value, bytes):
        text = f"<bytes: {len(value)}; base64={base64.b64encode(value[:256]).decode('ascii')}>"
    elif isinstance(value, Sequence):
        text = f"Sequence ({len(value)} item{'s' if len(value) != 1 else ''})"
    else:
        try:
            text = "\\".join(str(v) for v in value) if isinstance(value, (list, tuple)) else str(value)
        except Exception:
            text = repr(value)
    return text[:limit] + ("…" if len(text) > limit else "")


def flatten_tags(dataset: Dataset, parent_path: str = "") -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    for element in dataset:
        tag = tag_id(element)
        path = f"{parent_path}/{tag}" if parent_path else tag
        is_sequence = element.VR == "SQ"
        records.append({
            "tag": tag, "keyword": element.keyword or "", "name": element.name or "Unknown",
            "vr": element.VR, "value": stringify(element.value), "is_private": bool(element.tag.is_private),
            "is_sequence": is_sequence, "parent_path": parent_path, "length": getattr(element, "VL", None),
        })
        if is_sequence:
            for index, item in enumerate(element.value):
                records.extend(flatten_tags(item, f"{path}[{index}]"))
    return records


def _get(dataset: Dataset, keyword: str) -> str | None:
    try:
        element = dataset.data_element(keyword)
    except KeyError:
        element = None
    return stringify(element.value).strip() if element is not None else None


def read_metadata(path: Path) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    dataset = pydicom.dcmread(str(path), stop_before_pixels=True, force=True)
    if not dataset and not dataset.file_meta:
        raise ValueError("File does not contain recognizable DICOM metadata.")
    tags = flatten_tags(dataset)
    metadata = {
        "patient_name": _get(dataset, "PatientName"), "patient_id": _get(dataset, "PatientID"),
        "study_uid": _get(dataset, "StudyInstanceUID"), "study_date": _get(dataset, "StudyDate"),
        "study_description": _get(dataset, "StudyDescription"), "accession_number": _get(dataset, "AccessionNumber"),
        "series_uid": _get(dataset, "SeriesInstanceUID"), "series_number": _get(dataset, "SeriesNumber"),
        "series_description": _get(dataset, "SeriesDescription"), "modality": _get(dataset, "Modality"),
        "manufacturer": _get(dataset, "Manufacturer"), "protocol_name": _get(dataset, "ProtocolName"),
        "body_part": _get(dataset, "BodyPartExamined"), "sop_uid": _get(dataset, "SOPInstanceUID"),
        "sop_class_uid": _get(dataset, "SOPClassUID"), "instance_number": _get(dataset, "InstanceNumber"),
        "rows": int(dataset.Rows) if getattr(dataset, "Rows", None) is not None else None,
        "columns": int(dataset.Columns) if getattr(dataset, "Columns", None) is not None else None,
        # stop_before_pixels intentionally omits PixelData; image geometry is a safe initial indicator.
        "has_pixel_data": bool(getattr(dataset, "Rows", None) and getattr(dataset, "Columns", None)),
        "full_json": json.dumps(tags, ensure_ascii=False),
    }
    return metadata, tags
