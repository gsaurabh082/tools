from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.database import Base
from app.models import DicomFile, DicomTag
from app.services.search_service import search_files


def test_searches_tags_and_date_range():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    file = DicomFile(file_path="sample.dcm", file_name="sample.dcm", is_valid_dicom=True, modality="CT", study_date="20260701")
    session.add(file); session.flush()
    session.add(DicomTag(file_id=file.id, tag="0018,9345", keyword="CTDIvol", name="CTDIvol", vr="FD", value="12.5", value_normalized="12.5", parent_path="")); session.commit()
    found, total = search_files(session, {"q": "tag:CTDIvol exists", "page": 1, "page_size": 50})
    assert total == 1 and found[0].id == file.id
    found, total = search_files(session, {"tag_filters": [{"tag": "CTDIvol", "operator": "exists"}, {"tag": "Modality", "operator": "equals", "value": "CT"}], "page": 1, "page_size": 50})
    assert total == 1 and found[0].id == file.id
    found, total = search_files(session, {"date_from": "2026-07-01", "date_to": "2026-07-31", "page": 1, "page_size": 50})
    assert total == 1 and found[0].modality == "CT"
