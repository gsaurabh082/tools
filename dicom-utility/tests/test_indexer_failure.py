from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.database import Base
from app.models import DicomFile
from app.services.indexer import IndexManager


def test_failed_reindex_clears_stale_metadata(tmp_path):
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    source = tmp_path / "broken.dcm"
    source.write_bytes(b"not a DICOM file")
    record = DicomFile(
        file_path=str(source),
        file_name=source.name,
        is_valid_dicom=True,
        patient_id="old-patient",
        study_uid="old-study",
        sop_uid="old-instance",
        full_json="[]",
        file_hash="old-hash",
    )
    session.add(record)
    session.commit()

    IndexManager()._record_failure(session, source, "Unreadable DICOM")
    session.commit()

    refreshed = session.get(DicomFile, record.id)
    assert refreshed.is_valid_dicom is False
    assert refreshed.parse_error == "Unreadable DICOM"
    assert refreshed.patient_id is None
    assert refreshed.study_uid is None
    assert refreshed.sop_uid is None
    assert refreshed.full_json is None
    assert refreshed.file_hash is None
    session.close()
