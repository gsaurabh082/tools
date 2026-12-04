import json

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.database import Base, get_db
from app.main import app
from app.models import DicomFile, DicomTag


def test_bulk_edit_updates_indexed_metadata_and_tags_only():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    session_factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    def override_db():
        with session_factory() as session:
            yield session

    app.dependency_overrides[get_db] = override_db
    try:
        with session_factory() as session:
            first = DicomFile(
                file_path="first.dcm", file_name="first.dcm", is_valid_dicom=True,
                study_description="Before", full_json=json.dumps([
                    {"tag": "0008,1030", "keyword": "StudyDescription", "value": "Before"},
                ]),
            )
            second = DicomFile(
                file_path="second.dcm", file_name="second.dcm", is_valid_dicom=True,
                study_description="Before", full_json=json.dumps([
                    {"tag": "0008,1030", "keyword": "StudyDescription", "value": "Before"},
                ]),
            )
            session.add_all([first, second])
            session.flush()
            session.add_all([
                DicomTag(file_id=item.id, tag="0008,1030", keyword="StudyDescription",
                         name="Study Description", vr="LO", value="Before",
                         value_normalized="before", parent_path="")
                for item in (first, second)
            ])
            ids = [first.id, second.id]
            session.commit()

        client = TestClient(app)
        response = client.post("/api/search/results/bulk-metadata", json={
            "file_ids": ids,
            "field": "study_description",
            "value": "Corrected study",
        })
        assert response.status_code == 200
        assert response.json()["updated"] == 2
        assert response.json()["source_files_changed"] is False

        with session_factory() as session:
            files = session.scalars(select(DicomFile).order_by(DicomFile.id)).all()
            tags = session.scalars(select(DicomTag).order_by(DicomTag.file_id)).all()
            assert [item.study_description for item in files] == ["Corrected study", "Corrected study"]
            assert [item.value for item in tags] == ["Corrected study", "Corrected study"]
            assert [item.value_normalized for item in tags] == ["corrected study", "corrected study"]
            assert all(json.loads(item.full_json)[0]["value"] == "Corrected study" for item in files)

        missing_response = client.post("/api/search/results/bulk-metadata", json={
            "file_ids": [ids[0], 99999],
            "field": "study_description",
            "value": "Must not partially apply",
        })
        assert missing_response.status_code == 404
        with session_factory() as session:
            unchanged = session.get(DicomFile, ids[0])
            assert unchanged.study_description == "Corrected study"
    finally:
        app.dependency_overrides.pop(get_db, None)
        engine.dispose()


def test_search_and_instance_pages_render_navigation_controls():
    client = TestClient(app)
    search = client.get("/search")
    instance = client.get("/files/17")
    settings = client.get("/settings")

    assert search.status_code == 200
    assert 'id="search-preset"' in search.text
    assert 'id="bulk-edit-form"' in search.text
    assert "onclick=\"location.href" not in search.text
    assert instance.status_code == 200
    assert 'src="/static/js/viewer.js"' in instance.text
    assert settings.status_code == 200
    assert "window.location.assign('/')" in settings.text
    assert client.get("/static/css/layout.css").status_code == 200
    assert client.get("/static/js/search.js").status_code == 200
