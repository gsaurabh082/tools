from app.models import DicomFile, DicomTag
from app.services.compare_service import compare_files


def test_compare_marks_changes():
    a, b = DicomFile(file_path="a", file_name="a"), DicomFile(file_path="b", file_name="b")
    a.tags = [DicomTag(tag="0008,0060", keyword="Modality", name="Modality", vr="CS", value="CT", value_normalized="ct", parent_path="")]
    b.tags = [DicomTag(tag="0008,0060", keyword="Modality", name="Modality", vr="CS", value="MR", value_normalized="mr", parent_path="")]
    assert compare_files(a, b)[0]["status"] == "different"
