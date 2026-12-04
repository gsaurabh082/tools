from app.models import DicomFile
from app.services.privacy_service import redact_file


def test_list_payload_masks_patient_id_and_omits_source_path():
    file = DicomFile(
        id=1,
        file_path=r"C:\Studies\Patient-123\image.dcm",
        file_name="image.dcm",
        patient_id="Patient-123",
    )

    result = redact_file(file, {"mask_patient_id": "true"})

    assert result["patient_id"] == "*********23"
    assert "file_path" not in result
    assert redact_file(file, {"mask_patient_id": "false"}, include_path=True)["file_path"] == file.file_path
