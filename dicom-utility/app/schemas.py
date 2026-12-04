from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, model_validator


class IndexRequest(BaseModel):
    root_path: str | None = None


class SettingsUpdate(BaseModel):
    dicom_root: str | None = None
    mask_patient_name: bool | None = None
    mask_patient_id: bool | None = None
    external_viewer_enabled: bool | None = None
    external_viewer_path: str | None = None
    external_viewer_args: str | None = None
    claude_enabled: bool | None = None
    claude_path: str | None = None
    claude_allow_metadata: bool | None = None


class TagFilter(BaseModel):
    tag: str = Field(min_length=1, max_length=128)
    operator: str = Field(default="exists", pattern="^(contains|equals|starts_with|exists|missing)$")
    value: str | None = Field(default=None, max_length=2000)

    @model_validator(mode="after")
    def require_match_value(self):
        if self.operator in {"contains", "equals", "starts_with"} and not (self.value or "").strip():
            raise ValueError("Enter a value for contains, equals, or starts with tag conditions.")
        return self


class AdvancedSearch(BaseModel):
    q: str = ""
    tag: str | None = None
    operator: str = Field(default="contains", pattern="^(contains|equals|starts_with|exists|missing)$")
    value: str | None = None
    tag_filters: list[TagFilter] = Field(default_factory=list, max_length=12)
    modality: str | None = None
    date_from: str | None = None
    date_to: str | None = None
    errors_only: bool = False
    duplicate_sop: bool = False
    page: int = Field(default=1, ge=1)
    page_size: int = Field(default=50, ge=1, le=250)


class DatasetPreparePreviewRequest(BaseModel):
    criteria: AdvancedSearch


class DatasetPrepareRequest(BaseModel):
    destination_path: str = Field(min_length=1, max_length=2000)
    criteria: AdvancedSearch


class BulkMetadataEdit(BaseModel):
    file_ids: list[int] = Field(min_length=1, max_length=100)
    field: Literal[
        "study_description", "accession_number", "series_description",
        "protocol_name", "body_part", "manufacturer",
    ]
    value: str = Field(min_length=1, max_length=256)


class DicomTagEdit(BaseModel):
    file_ids: list[int] = Field(min_length=1, max_length=100)
    operation: Literal["add", "update", "set", "remove"]
    tag: str = Field(min_length=1, max_length=128)
    value: str | None = Field(default=None, max_length=4000)
    vr: str | None = Field(default=None, min_length=2, max_length=2)


class CompareRequest(BaseModel):
    file_a_id: int
    file_b_id: int


class ClaudeScriptRequest(BaseModel):
    request: str = Field(min_length=3, max_length=4000)
    file_ids: list[int] = Field(default_factory=list, max_length=10)
    include_metadata: bool = False
