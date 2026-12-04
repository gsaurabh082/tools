import hashlib

from fastapi.testclient import TestClient
from pydicom import dcmread
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app import main
from app.database import Base, get_db
from app.models import AppSetting, DicomFile, DicomTag
from app.services.dicom_reader import read_metadata
from .test_dicom_reader import make_test_dicom


def test_api_edit_updates_source_and_index_and_restore_reverses_both(tmp_path, monkeypatch):
    root = tmp_path / "dicom"
    root.mkdir()
    source = make_test_dicom(root / "sample.dcm")
    stat = source.stat()
    metadata, tag_rows = read_metadata(source)
    file_hash = hashlib.sha256(source.read_bytes()).hexdigest()

    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    session_factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    def override_db():
        with session_factory() as session:
            yield session

    main.app.dependency_overrides[get_db] = override_db
    monkeypatch.setattr(main, "APP_DATA_DIR", tmp_path / "app-data")
    try:
        with session_factory() as session:
            item = DicomFile(
                file_path=str(source), file_name=source.name, file_size=stat.st_size,
                modified_time=stat.st_mtime, file_hash=file_hash, is_valid_dicom=True,
                **metadata,
            )
            session.add(item)
            session.flush()
            file_id = item.id
            session.add(AppSetting(key="dicom_root", value=str(root)))
            session.add_all([
                DicomTag(
                    file_id=file_id, tag=tag["tag"], keyword=tag["keyword"],
                    name=tag["name"], vr=tag["vr"], value=tag["value"],
                    value_normalized=tag["value"].lower(), is_private=tag["is_private"],
                    is_sequence=tag["is_sequence"], parent_path=tag["parent_path"],
                )
                for tag in tag_rows
            ])
            session.commit()

        client = TestClient(main.app)
        response = client.post("/api/dicom/tags/edit", json={
            "file_ids": [file_id],
            "operation": "add",
            "tag": "StudyDescription",
            "value": "Synthetic API edit",
        })
        assert response.status_code == 200, response.text
        result = response.json()
        assert result["source_files_changed"] is True
        assert result["updated"] == 1
        assert dcmread(source, force=True).StudyDescription == "Synthetic API edit"

        with session_factory() as session:
            item = session.get(DicomFile, file_id)
            assert item.study_description == "Synthetic API edit"
            tag = session.scalar(select(DicomTag).where(
                DicomTag.file_id == file_id,
                DicomTag.keyword == "StudyDescription",
            ))
            assert tag.value == "Synthetic API edit"

        restored = client.post(f"/api/dicom/tags/restore/{result['backup_id']}")
        assert restored.status_code == 200, restored.text
        assert dcmread(source, force=True).get("StudyDescription") is None
        with session_factory() as session:
            assert session.get(DicomFile, file_id).study_description is None
    finally:
        main.app.dependency_overrides.pop(get_db, None)
        engine.dispose()
