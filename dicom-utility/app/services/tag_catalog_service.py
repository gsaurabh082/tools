from __future__ import annotations

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from ..models import DicomTag

# These are high-value developer and QA tags. The catalog also adds every tag
# actually found in the local index, including private/vendor tags.
CURATED_TAGS = [
    ("0010,0010", "PatientName", "Patient's Name", "PN", "Patient"),
    ("0010,0020", "PatientID", "Patient ID", "LO", "Patient"),
    ("0010,0030", "PatientBirthDate", "Patient's Birth Date", "DA", "Patient"),
    ("0008,0020", "StudyDate", "Study Date", "DA", "Study"),
    ("0008,0030", "StudyTime", "Study Time", "TM", "Study"),
    ("0008,0050", "AccessionNumber", "Accession Number", "SH", "Study"),
    ("0008,0090", "ReferringPhysicianName", "Referring Physician's Name", "PN", "Study"),
    ("0020,000D", "StudyInstanceUID", "Study Instance UID", "UI", "Study"),
    ("0008,1030", "StudyDescription", "Study Description", "LO", "Study"),
    ("0020,000E", "SeriesInstanceUID", "Series Instance UID", "UI", "Series"),
    ("0020,0011", "SeriesNumber", "Series Number", "IS", "Series"),
    ("0008,103E", "SeriesDescription", "Series Description", "LO", "Series"),
    ("0008,0060", "Modality", "Modality", "CS", "Series"),
    ("0018,0015", "BodyPartExamined", "Body Part Examined", "CS", "Series"),
    ("0018,1030", "ProtocolName", "Protocol Name", "LO", "Series"),
    ("0008,0070", "Manufacturer", "Manufacturer", "LO", "Equipment"),
    ("0008,1090", "ManufacturerModelName", "Manufacturer's Model Name", "LO", "Equipment"),
    ("0008,1010", "StationName", "Station Name", "SH", "Equipment"),
    ("0008,0018", "SOPInstanceUID", "SOP Instance UID", "UI", "Instance"),
    ("0008,0016", "SOPClassUID", "SOP Class UID", "UI", "Instance"),
    ("0020,0013", "InstanceNumber", "Instance Number", "IS", "Instance"),
    ("0008,0008", "ImageType", "Image Type", "CS", "Image"),
    ("0028,0010", "Rows", "Rows", "US", "Pixel"),
    ("0028,0011", "Columns", "Columns", "US", "Pixel"),
    ("0028,0030", "PixelSpacing", "Pixel Spacing", "DS", "Pixel"),
    ("0028,0004", "PhotometricInterpretation", "Photometric Interpretation", "CS", "Pixel"),
    ("0028,0100", "BitsAllocated", "Bits Allocated", "US", "Pixel"),
    ("0028,0101", "BitsStored", "Bits Stored", "US", "Pixel"),
    ("0028,1050", "WindowCenter", "Window Center", "DS", "Pixel"),
    ("0028,1051", "WindowWidth", "Window Width", "DS", "Pixel"),
    ("0028,1052", "RescaleIntercept", "Rescale Intercept", "DS", "Pixel"),
    ("0028,1053", "RescaleSlope", "Rescale Slope", "DS", "Pixel"),
    ("0018,0050", "SliceThickness", "Slice Thickness", "DS", "Acquisition"),
    ("0018,0088", "SpacingBetweenSlices", "Spacing Between Slices", "DS", "Acquisition"),
    ("0018,0060", "KVP", "KVP", "DS", "Dose"),
    ("0018,1152", "Exposure", "Exposure", "IS", "Dose"),
    ("0018,9345", "CTDIvol", "CTDIvol", "FD", "Dose"),
    ("0018,9323", "ExposureModulationType", "Exposure Modulation Type", "CS", "Dose"),
    ("0018,0080", "RepetitionTime", "Repetition Time", "DS", "MR"),
    ("0018,0081", "EchoTime", "Echo Time", "DS", "MR"),
    ("0018,1314", "FlipAngle", "Flip Angle", "DS", "MR"),
    ("0018,0087", "MagneticFieldStrength", "Magnetic Field Strength", "DS", "MR"),
    ("0002,0010", "TransferSyntaxUID", "Transfer Syntax UID", "UI", "File Meta"),
]

USE_CASES = [
    {"name": "CT dose review", "description": "Find CT dose and acquisition attributes.", "tags": ["CTDIvol", "KVP", "Exposure", "ProtocolName", "BodyPartExamined"]},
    {"name": "Pixel pipeline", "description": "Troubleshoot rendering, windowing, and stored pixel format.", "tags": ["Rows", "Columns", "PhotometricInterpretation", "BitsAllocated", "BitsStored", "WindowCenter", "WindowWidth", "RescaleSlope", "RescaleIntercept"]},
    {"name": "Series QA", "description": "Validate hierarchy, ordering, and transfer syntax.", "tags": ["StudyInstanceUID", "SeriesInstanceUID", "SOPInstanceUID", "InstanceNumber", "SeriesDescription", "TransferSyntaxUID"]},
    {"name": "MR protocol review", "description": "Inspect common MR timing and field-strength settings.", "tags": ["RepetitionTime", "EchoTime", "FlipAngle", "MagneticFieldStrength", "ProtocolName"]},
    {"name": "Vendor/device triage", "description": "Compare scanner, station, and software-related metadata.", "tags": ["Manufacturer", "ManufacturerModelName", "StationName", "Modality", "SOPClassUID"]},
]


def _matches(item: dict, query: str) -> bool:
    if not query:
        return True
    needle = query.lower()
    return any(needle in str(item.get(field, "")).lower() for field in ("tag", "keyword", "name", "category"))


def tag_catalog(db: Session, query: str = "", category: str = "", limit: int = 150) -> dict:
    query = query.strip()
    items = {
        (tag, keyword): {"tag": tag, "keyword": keyword, "name": name, "vr": vr, "category": group, "file_count": 0, "is_private": False, "is_sequence": False, "source": "curated"}
        for tag, keyword, name, vr, group in CURATED_TAGS
    }
    statement = select(DicomTag.tag, DicomTag.keyword, DicomTag.name, DicomTag.vr, func.count(func.distinct(DicomTag.file_id)).label("file_count"), func.max(DicomTag.is_private).label("is_private"), func.max(DicomTag.is_sequence).label("is_sequence")).group_by(DicomTag.tag, DicomTag.keyword, DicomTag.name, DicomTag.vr)
    if query:
        needle = f"%{query.lower()}%"
        statement = statement.where(or_(func.lower(DicomTag.tag).like(needle), func.lower(DicomTag.keyword).like(needle), func.lower(DicomTag.name).like(needle)))
    for row in db.execute(statement).all():
        tag, keyword, name, vr, file_count, is_private, is_sequence = row
        key = (tag, keyword)
        if key in items:
            items[key].update({"file_count": file_count, "is_private": bool(is_private), "is_sequence": bool(is_sequence), "source": "both"})
        else:
            items[key] = {"tag": tag, "keyword": keyword, "name": name, "vr": vr, "category": "Private" if is_private else "Indexed", "file_count": file_count, "is_private": bool(is_private), "is_sequence": bool(is_sequence), "source": "indexed"}
    filtered = [item for item in items.values() if _matches(item, query) and (not category or item["category"].lower() == category.lower())]
    filtered.sort(key=lambda item: (item["category"], -item["file_count"], item["keyword"] or item["tag"]))
    return {"items": filtered[:limit], "categories": sorted({item["category"] for item in items.values()}), "total": len(filtered)}
