from app.services.preview_service import preview_png
from .test_dicom_reader import make_test_dicom


def test_preview_returns_png(tmp_path):
    result = preview_png(make_test_dicom(tmp_path / "image.dcm"))
    assert result.startswith(b"\x89PNG\r\n\x1a\n")
