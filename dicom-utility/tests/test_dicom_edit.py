import hashlib

import pytest
from pydicom import dcmread

from app.services.dicom_edit_service import DicomEditError, edit_dicom_batch, resolve_edit_tag, restore_dicom_batch
from .test_dicom_reader import make_test_dicom


def test_add_update_remove_and_restore_preserve_pixels(tmp_path):
    root = tmp_path / "dicom"
    root.mkdir()
    source = make_test_dicom(root / "sample.dcm")
    backups = tmp_path / "backups"
    original = dcmread(source, force=True)
    pixel_bytes = original.PixelData
    transfer_syntax = original.file_meta.TransferSyntaxUID

    added = edit_dicom_batch([(1, source, None)], "add", "StudyDescription", "Initial description", backups, root)
    dataset = dcmread(source, force=True)
    assert dataset.StudyDescription == "Initial description"
    assert dataset.PixelData == pixel_bytes
    assert dataset.file_meta.TransferSyntaxUID == transfer_syntax

    updated = edit_dicom_batch([(1, source, None)], "update", "StudyDescription", "Updated description", backups, root)
    assert dcmread(source, force=True).StudyDescription == "Updated description"

    removed = edit_dicom_batch([(1, source, None)], "remove", "StudyDescription", None, backups, root)
    assert "StudyDescription" not in dcmread(source, force=True)
    restored = restore_dicom_batch(removed["backup_id"], backups, root)
    assert restored["file_ids"] == [1]
    assert dcmread(source, force=True).StudyDescription == "Updated description"
    assert dcmread(source, force=True).PixelData == pixel_bytes
    assert dcmread(source, force=True).file_meta.TransferSyntaxUID == transfer_syntax
    assert added["backup_id"] != updated["backup_id"] != removed["backup_id"]


def test_batch_preflight_rejects_corrupt_target_before_any_write(tmp_path):
    root = tmp_path / "dicom"
    root.mkdir()
    source = make_test_dicom(root / "first.dcm")
    corrupt = root / "second.dcm"
    corrupt.write_bytes(b"not a DICOM file")
    original = source.read_bytes()

    with pytest.raises(DicomEditError, match="Could not read DICOM"):
        edit_dicom_batch(
            [(1, source, None), (2, corrupt, None)],
            "add", "StudyDescription", "Test", tmp_path / "backups", root,
        )

    assert source.read_bytes() == original
    assert not (tmp_path / "backups").exists()


def test_rejects_pixel_and_identity_uid_tags_and_stale_hash(tmp_path):
    with pytest.raises(DicomEditError, match="protected"):
        resolve_edit_tag("PixelData")
    with pytest.raises(DicomEditError, match="protected"):
        resolve_edit_tag("StudyInstanceUID")

    root = tmp_path / "dicom"
    root.mkdir()
    source = make_test_dicom(root / "sample.dcm")
    stale_hash = hashlib.sha256(b"different source").hexdigest()
    with pytest.raises(DicomEditError, match="changed since indexing"):
        edit_dicom_batch(
            [(1, source, stale_hash)],
            "add", "StudyDescription", "Test", tmp_path / "backups", root,
        )
    assert not (tmp_path / "backups").exists()


def test_edit_batch_rejects_backup_inside_dicom_root(tmp_path):
    root = tmp_path / "dicom"
    root.mkdir()
    source = make_test_dicom(root / "sample.dcm")
    with pytest.raises(DicomEditError, match="outside"):
        edit_dicom_batch(
            [(1, source, None)],
            "add", "StudyDescription", "Test", root / "backups", root,
        )


def test_set_adds_or_updates_across_mixed_files(tmp_path):
    root = tmp_path / "dicom"
    root.mkdir()
    first = make_test_dicom(root / "first.dcm")
    second = make_test_dicom(root / "second.dcm")
    existing = dcmread(second, force=True)
    existing.StudyDescription = "Old description"
    existing.save_as(second, enforce_file_format=True)

    result = edit_dicom_batch(
        [(1, first, None), (2, second, None)],
        "set", "StudyDescription", "Common description", tmp_path / "backups", root,
    )

    assert result["updated"] == 2
    assert dcmread(first, force=True).StudyDescription == "Common description"
    assert dcmread(second, force=True).StudyDescription == "Common description"
