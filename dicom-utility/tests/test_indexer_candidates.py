from app.services.indexer import is_dicom_candidate
from .test_dicom_reader import make_test_dicom


def test_accepts_vendor_named_dicom_and_rejects_other_extensions(tmp_path):
    vendor_named = make_test_dicom(tmp_path / "image.SCDC.1")
    non_dicom = tmp_path / "notes.1"
    non_dicom.write_text("not a DICOM file", encoding="utf-8")
    assert is_dicom_candidate(vendor_named) is True
    assert is_dicom_candidate(non_dicom) is False
