from __future__ import annotations

from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .database import Base


class DicomFile(Base):
    __tablename__ = "dicom_files"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    file_path: Mapped[str] = mapped_column(String, unique=True, index=True)
    file_name: Mapped[str] = mapped_column(String)
    file_size: Mapped[int] = mapped_column(Integer, default=0)
    modified_time: Mapped[float] = mapped_column(default=0.0)
    file_hash: Mapped[str | None] = mapped_column(String, nullable=True)
    is_valid_dicom: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    has_pixel_data: Mapped[bool] = mapped_column(Boolean, default=False)
    parse_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    patient_name: Mapped[str | None] = mapped_column(String, nullable=True)
    patient_id: Mapped[str | None] = mapped_column(String, nullable=True, index=True)
    study_uid: Mapped[str | None] = mapped_column(String, nullable=True, index=True)
    study_date: Mapped[str | None] = mapped_column(String, nullable=True, index=True)
    study_description: Mapped[str | None] = mapped_column(String, nullable=True)
    accession_number: Mapped[str | None] = mapped_column(String, nullable=True)
    series_uid: Mapped[str | None] = mapped_column(String, nullable=True, index=True)
    series_number: Mapped[str | None] = mapped_column(String, nullable=True)
    series_description: Mapped[str | None] = mapped_column(String, nullable=True)
    modality: Mapped[str | None] = mapped_column(String, nullable=True, index=True)
    manufacturer: Mapped[str | None] = mapped_column(String, nullable=True)
    protocol_name: Mapped[str | None] = mapped_column(String, nullable=True)
    body_part: Mapped[str | None] = mapped_column(String, nullable=True)
    sop_uid: Mapped[str | None] = mapped_column(String, nullable=True, index=True)
    sop_class_uid: Mapped[str | None] = mapped_column(String, nullable=True)
    instance_number: Mapped[str | None] = mapped_column(String, nullable=True)
    rows: Mapped[int | None] = mapped_column(Integer, nullable=True)
    columns: Mapped[int | None] = mapped_column(Integer, nullable=True)
    full_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    tags: Mapped[list["DicomTag"]] = relationship(back_populates="file", cascade="all, delete-orphan")


class DicomTag(Base):
    __tablename__ = "dicom_tags"
    __table_args__ = (UniqueConstraint("file_id", "tag", "parent_path", name="uq_file_tag_path"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    file_id: Mapped[int] = mapped_column(ForeignKey("dicom_files.id"), index=True)
    tag: Mapped[str] = mapped_column(String, index=True)
    keyword: Mapped[str] = mapped_column(String, index=True)
    name: Mapped[str] = mapped_column(String)
    vr: Mapped[str] = mapped_column(String)
    value: Mapped[str] = mapped_column(Text)
    value_normalized: Mapped[str] = mapped_column(Text, index=True)
    is_private: Mapped[bool] = mapped_column(Boolean, default=False)
    is_sequence: Mapped[bool] = mapped_column(Boolean, default=False)
    parent_path: Mapped[str] = mapped_column(String, default="")
    file: Mapped[DicomFile] = relationship(back_populates="tags")


class AppSetting(Base):
    __tablename__ = "app_settings"
    key: Mapped[str] = mapped_column(String, primary_key=True)
    value: Mapped[str] = mapped_column(Text, default="")


class IndexJob(Base):
    __tablename__ = "index_jobs"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    status: Mapped[str] = mapped_column(String, default="idle")
    root_path: Mapped[str] = mapped_column(String, default="")
    scanned: Mapped[int] = mapped_column(Integer, default=0)
    indexed: Mapped[int] = mapped_column(Integer, default=0)
    errors: Mapped[int] = mapped_column(Integer, default=0)
    message: Mapped[str] = mapped_column(Text, default="")
    started_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    ended_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
