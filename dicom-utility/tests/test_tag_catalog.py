from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.database import Base
from app.models import DicomFile, DicomTag
from app.services.tag_catalog_service import tag_catalog


def test_catalog_combines_curated_and_indexed_tags():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    file = DicomFile(file_path="a.dcm", file_name="a.dcm")
    session.add(file); session.flush()
    session.add(DicomTag(file_id=file.id, tag="0018,9345", keyword="CTDIvol", name="CTDIvol", vr="FD", value="12.5", value_normalized="12.5", parent_path="")); session.commit()
    catalog = tag_catalog(session, "ctdivol")
    item = next(tag for tag in catalog["items"] if tag["keyword"] == "CTDIvol")
    assert item["source"] == "both"
    assert item["file_count"] == 1
