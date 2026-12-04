from __future__ import annotations

import re

from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session

from ..models import DicomFile, DicomTag

FIELD_MAP = {
    "patientname": DicomFile.patient_name, "patientid": DicomFile.patient_id,
    "studyinstanceuid": DicomFile.study_uid, "studydate": DicomFile.study_date,
    "studydescription": DicomFile.study_description, "accessionnumber": DicomFile.accession_number,
    "seriesinstanceuid": DicomFile.series_uid, "seriesdescription": DicomFile.series_description,
    "seriesnumber": DicomFile.series_number, "modality": DicomFile.modality,
    "manufacturer": DicomFile.manufacturer, "protocolname": DicomFile.protocol_name,
    "bodypartexamined": DicomFile.body_part, "sopinstanceuid": DicomFile.sop_uid,
    "sopclassuid": DicomFile.sop_class_uid, "instancenumber": DicomFile.instance_number,
}


def _tag_clause(tag: str, operator: str, value: str | None):
    needle = (value or "").lower()
    base = or_(DicomTag.keyword.ilike(tag), DicomTag.tag.ilike(tag.replace(" ", "").upper()))
    if operator == "exists": return DicomFile.id.in_(select(DicomTag.file_id).where(base))
    if operator == "missing":
        present = select(DicomTag.file_id).where(base)
        return ~DicomFile.id.in_(present)
    if operator == "equals": return DicomFile.id.in_(select(DicomTag.file_id).where(base, DicomTag.value_normalized == needle))
    if operator == "starts_with": return DicomFile.id.in_(select(DicomTag.file_id).where(base, DicomTag.value_normalized.like(f"{needle}%")))
    return DicomFile.id.in_(select(DicomTag.file_id).where(base, DicomTag.value_normalized.contains(needle)))


def _field_clause(name: str, operator: str, value: str | None):
    col = FIELD_MAP.get(name.lower())
    if col is None: return _tag_clause(name, operator, value)
    if operator == "exists": return col.is_not(None)
    if operator == "missing": return or_(col.is_(None), col == "")
    if operator == "equals": return func.lower(col) == (value or "").lower()
    if operator == "starts_with": return func.lower(col).like(f"{(value or '').lower()}%")
    return func.lower(col).contains((value or "").lower())


def _parse_query(query: str):
    query = query.strip()
    match = re.match(r"^([A-Za-z0-9_,]+)\s+(contains|equals|starts[_ ]with)\s+(.+)$", query, re.I)
    if match:
        return ("field", match.group(1), match.group(2).lower().replace(" ", "_"), match.group(3).strip().strip('"'))
    if ":" in query:
        name, value = query.split(":", 1)
        if name.lower() == "tag" and value.lower().endswith(" exists"):
            return ("field", value[:-7].strip(), "exists", None)
        return ("special", name.lower(), value.strip())
    return None


def search_files(db: Session, criteria: dict) -> tuple[list[DicomFile], int]:
    stmt = select(DicomFile)
    predicates = []
    if criteria.get("valid_only"):
        predicates.append(DicomFile.is_valid_dicom.is_(True))
    q = (criteria.get("q") or "").strip()
    parsed = _parse_query(q)
    if parsed and parsed[0] == "field":
        predicates.append(_field_clause(parsed[1], parsed[2], parsed[3]))
    elif parsed and parsed[0] == "special":
        name, value = parsed[1], parsed[2]
        if name == "modality": predicates.append(func.lower(DicomFile.modality) == value.lower())
        elif name == "errors" and value.lower() in {"true", "1", "yes"}: predicates.append(DicomFile.parse_error.is_not(None))
        elif name == "missing": predicates.append(_field_clause(value, "missing", None))
        elif name == "duplicate" and value.lower() in {"sopinstanceuid", "sopuid"}:
            duplicates = select(DicomFile.sop_uid).where(DicomFile.sop_uid.is_not(None)).group_by(DicomFile.sop_uid).having(func.count(DicomFile.id) > 1)
            predicates.append(DicomFile.sop_uid.in_(duplicates))
        elif name == "tag": predicates.append(_field_clause(value, "exists", None))
        else: predicates.append(_field_clause(name, "contains", value))
    elif q:
        needle = q.lower()
        tag_matches = select(DicomTag.file_id).where(or_(DicomTag.value_normalized.contains(needle), func.lower(DicomTag.keyword).contains(needle), DicomTag.tag.contains(needle.upper())))
        predicates.append(or_(func.lower(DicomFile.file_name).contains(needle), func.lower(DicomFile.patient_id).contains(needle), func.lower(DicomFile.study_description).contains(needle), func.lower(DicomFile.series_description).contains(needle), func.lower(DicomFile.sop_uid).contains(needle), DicomFile.id.in_(tag_matches)))
    if criteria.get("tag"):
        predicates.append(_field_clause(criteria["tag"], criteria.get("operator", "contains"), criteria.get("value")))
    for tag_filter in criteria.get("tag_filters") or []:
        data = tag_filter if isinstance(tag_filter, dict) else tag_filter.model_dump()
        predicates.append(_field_clause(data["tag"], data.get("operator", "exists"), data.get("value")))
    if criteria.get("modality"):
        predicates.append(func.lower(DicomFile.modality) == criteria["modality"].lower())
    if criteria.get("date_from"): predicates.append(DicomFile.study_date >= str(criteria["date_from"]).replace("-", ""))
    if criteria.get("date_to"): predicates.append(DicomFile.study_date <= str(criteria["date_to"]).replace("-", ""))
    if criteria.get("errors_only"): predicates.append(DicomFile.parse_error.is_not(None))
    if criteria.get("duplicate_sop"):
        duplicates = select(DicomFile.sop_uid).where(DicomFile.sop_uid.is_not(None)).group_by(DicomFile.sop_uid).having(func.count(DicomFile.id) > 1)
        predicates.append(DicomFile.sop_uid.in_(duplicates))
    if predicates: stmt = stmt.where(and_(*predicates))
    count = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    page, page_size = criteria.get("page", 1), criteria.get("page_size", 50)
    files = db.scalars(stmt.order_by(DicomFile.study_date.desc(), DicomFile.id.desc()).offset((page - 1) * page_size).limit(page_size)).all()
    return files, count
