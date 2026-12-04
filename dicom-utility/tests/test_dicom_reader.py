from pathlib import Path

import numpy as np
from pydicom.dataset import FileDataset, FileMetaDataset
from pydicom.uid import ExplicitVRLittleEndian, SecondaryCaptureImageStorage, generate_uid

from app.services.dicom_reader import read_metadata


def make_test_dicom(path: Path) -> Path:
    meta = FileMetaDataset()
    meta.MediaStorageSOPClassUID = SecondaryCaptureImageStorage
    meta.MediaStorageSOPInstanceUID = generate_uid()
    meta.TransferSyntaxUID = ExplicitVRLittleEndian
    ds = FileDataset(str(path), {}, file_meta=meta, preamble=b"\0" * 128)
    ds.PatientName = "Test^Person"; ds.PatientID = "P-001"; ds.StudyInstanceUID = generate_uid()
    ds.SeriesInstanceUID = generate_uid(); ds.SOPInstanceUID = meta.MediaStorageSOPInstanceUID
    ds.SOPClassUID = SecondaryCaptureImageStorage; ds.Modality = "OT"; ds.Rows = 2; ds.Columns = 2
    ds.BitsAllocated = 16; ds.BitsStored = 16; ds.HighBit = 15; ds.PixelRepresentation = 0
    ds.SamplesPerPixel = 1; ds.PhotometricInterpretation = "MONOCHROME2"
    ds.PixelData = np.array([[0, 10], [100, 500]], dtype=np.uint16).tobytes(); ds.save_as(path)
    return path


def test_extracts_metadata_and_tags(tmp_path):
    metadata, tags = read_metadata(make_test_dicom(tmp_path / "sample.dcm"))
    assert metadata["patient_id"] == "P-001"
    assert metadata["modality"] == "OT"
    assert metadata["has_pixel_data"] is True
    assert any(tag["keyword"] == "PatientID" for tag in tags)
