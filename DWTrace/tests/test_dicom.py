import gzip
import io
from pydicom.dataset import Dataset, FileDataset, FileMetaDataset
from pydicom.uid import ExplicitVRLittleEndian
from app.dicom_inspector import inspect_dicom, parse_profiles


def sample():
    meta = FileMetaDataset()
    meta.TransferSyntaxUID = ExplicitVRLittleEndian
    meta.MediaStorageSOPClassUID = '1.2.840.10008.5.1.4.1.1.2'
    meta.MediaStorageSOPInstanceUID = '1.2.3.4'
    data = FileDataset(None, {}, file_meta=meta, preamble=b'\0' * 128)
    data.PatientName = 'Example^Patient'
    data.PatientID = 'synthetic-identifier'
    data.KVP = 120
    item = Dataset()
    item.SeriesInstanceUID = '1.2.3.5'
    data.ReferencedSeriesSequence = [item]
    buffer = io.BytesIO()
    data.save_as(buffer, enforce_file_format=True)
    return gzip.compress(buffer.getvalue())


def test_gzip_dicom_masks_identifiers_and_keeps_nested_paths():
    result = inspect_dicom(sample())
    assert next(t for t in result['tags'] if t['tag'] == '00100010')['value'] == '[hidden — identifiers]'
    assert any(t['path'] == '00081115[0]/0020000E' for t in result['tags'])
    assert 'Example' not in str(result)
    revealed = inspect_dicom(sample(), reveal=True)
    assert 'Example^Patient' in str(revealed)


def test_profile_actions_are_separate_from_observations():
    result = parse_profiles([{'FACILITY_KEY': None, 'PARAM_VALUE': '-20'}], [
        {'ID': -20, 'TEMPLATE_CODE': 'TEST', 'TEMPLATE_DATA': 'Tag;Prefix;Rule;Percent;Version=1\n(0010,0010);;X;;\n(0010,0020);ABC;U;;'}])
    assert result['profiles'][0]['configured_for'] == [None]
    assert result['profiles'][0]['rules'][0]['action'] == 'Remove'
    assert 'not proof' in result['note']
