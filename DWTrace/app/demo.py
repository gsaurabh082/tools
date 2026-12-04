"""Synthetic demo study so every investigation feature can be tried without a DoseWatch database.

The translator and its rules are real (from the local dictionary). The DICOM file, the study, the processing states and the runtime
events are synthetic: no patient data exists anywhere in the demo. Everything is labelled as demo data in the result.
"""
import hashlib
import io
import json
import re
import tempfile
import uuid
from datetime import datetime, timezone
from pathlib import Path
from pydicom.dataset import Dataset, FileDataset, FileMetaDataset
from pydicom.uid import ExplicitVRLittleEndian
from app import investigate, trace
from app.runtime_events import RuntimeEvents, study_ref

DEMO_UID = '1.2.826.0.1.3680043.8.498.2026103000001'
DEMO_SALT = 'dwtrace-demo-salt'
PRESENT, ABSENT, READ_PRESENT = 14, 4, 12
SIMPLE_VALUES = {'CS': 'CT', 'DS': '1.5', 'IS': '3', 'LO': 'DEMO', 'SH': 'DEMO', 'DA': '20260101', 'TM': '101010', 'AE': 'DEMOAE',
                 'LT': 'demo', 'ST': 'demo', 'UI': '1.2.826.0.1.3680043.8.498.1', 'FL': 1.0, 'FD': 1.0, 'US': 1, 'UL': 1, 'SS': 1, 'SL': 1}
_CACHE = {}


def _usable(mapping):
    path = mapping.get('path') or ''
    return (not mapping['formula'] and mapping['kind'] == 'DICOM tag' and re.fullmatch(r'[0-9A-Fa-f]{8}', path)
            and mapping.get('vr') in SIMPLE_VALUES and not path.upper().startswith(('0010', '7FE0', '0008')))


def pick(catalog):
    """A CT translator with plenty of simple top-level rules; the one with the most rules, ties broken by code for stability."""
    best = None
    for t in sorted(catalog.translators.values(), key=lambda t: t['CODE']):
        if (t.get('MODALITY') or '').upper() != 'CT' or t.get('IS_IMAGE_TRANSLATOR'):
            continue  # a study translator, not a per-image one
        usable = [m for m in catalog.mappings(t['ID']) if _usable(m)]
        if len(usable) >= PRESENT + ABSENT and (best is None or len(usable) > len(best[1])):
            best = (t, usable)
    return best


def _dicom(rules):
    meta = FileMetaDataset()
    meta.TransferSyntaxUID = ExplicitVRLittleEndian
    meta.MediaStorageSOPClassUID = '1.2.840.10008.5.1.4.1.1.2'
    meta.MediaStorageSOPInstanceUID = DEMO_UID + '.1'
    ds = FileDataset(None, {}, file_meta=meta, preamble=b'\0' * 128)
    ds.add_new(0x00080060, 'CS', 'CT')
    ds.add_new(0x00081010, 'LO', 'DEMO-STATION')      # present in the file, mapped by no rule
    ds.add_new(0x00181000, 'LO', 'DEMO-DEVICE')
    for mapping in rules:
        ds.add_new(int(mapping['path'], 16), mapping['vr'], SIMPLE_VALUES[mapping['vr']])
    buffer = io.BytesIO()
    ds.save_as(buffer, enforce_file_format=True)
    return buffer.getvalue()


def _events(directory, translator, present, absent):
    now = datetime.now(timezone.utc).isoformat()
    ref = study_ref(DEMO_UID, DEMO_SALT)
    lines = []
    for mapping, outcome in [(m, 'found') for m in present[:READ_PRESENT]] + [(m, 'empty') for m in absent]:
        lines.append({'v': 1, 'event_id': str(uuid.uuid4()), 'ts': now, 'host': 'demo', 'study_ref': ref, 'translator': translator['CODE'],
                      'element': mapping['name'], 'tag_path': mapping['path'].upper(), 'vr': mapping['vr'], 'source': 'tag', 'scope': 'element',
                      'outcome': outcome, 'count': int(outcome == 'found')})
    (directory / 'tag-trace-demo.jsonl').write_text('\n'.join(json.dumps(x) for x in lines) + '\n', encoding='utf-8')
    association = hashlib.sha256(b'demo-association').hexdigest()[:16]

    def ingestion(decision, reason, counts=None, redelivery=0, pre_commit=False):
        event = {'v': 1, 'type': 'ingestion', 'event_id': str(uuid.uuid4()), 'ts': now, 'host': 'demo', 'component': 'serphylink',
                 'decision': decision, 'reason': reason, 'calling_aet': 'DEMO-CT', 'association_ref': association, 'study_ref': ref,
                 'redelivery': redelivery, 'natural_key': f'demo-{decision}-{reason}-{redelivery}'}
        if counts:
            event['counts'] = counts
        if pre_commit:
            event['pre_commit'] = True
        return event
    events = [ingestion('deferred', 'incomplete_study', redelivery=1),
              ingestion('duplicates_removed', 'too_many_objects', {'expected': 12, 'removed': 1}, pre_commit=True),
              ingestion('created', 'ok', {'expected': 12, 'stored': 11, 'missing': 1}, pre_commit=True)]
    (directory / 'ingestion-trace-demo.jsonl').write_text('\n'.join(json.dumps(x) for x in events) + '\n', encoding='utf-8')


def build(catalog):
    chosen = pick(catalog)
    if chosen is None:
        raise ValueError('The local dictionary has no CT translator with enough simple rules for the demo.')
    translator, usable = chosen
    present, absent = usable[:PRESENT], usable[PRESENT:PRESENT + ABSENT]
    directory = Path(tempfile.mkdtemp(prefix='dwtrace-demo-'))
    _events(directory, translator, present, absent)
    snapshot = {'study': {'ID': 0, 'MODALITY': 'CT', 'STUDY_INSTANCE_UID': DEMO_UID},
                'messages': [{'ID': 1, 'MESSAGE_TYPE': 'DICOM-RAW', 'TRANSLATOR_CODE': translator['CODE'], 'PROCESSING_STAGE': 'PROCESSED',
                              'PROCESSING_RETURN_CODE': 'PROCESSED_BY_TRANSLATOR', 'MANUFACTURERS_MODEL_NAME': translator.get('MODEL')},
                             {'ID': 2, 'MESSAGE_TYPE': 'DICOM-RAW', 'TRANSLATOR_CODE': translator['CODE'], 'PROCESSING_STAGE': 'IGNORED',
                              'PROCESSING_RETURN_CODE': 'IGNORED_DUPLICATED_DICOM_OBJECT', 'MANUFACTURERS_MODEL_NAME': translator.get('MODEL')}]}
    return {'snapshot': snapshot, 'dicom': _dicom(present), 'events': RuntimeEvents(directory, DEMO_SALT), 'translator': translator['CODE']}


def demo_trace(catalog, lineage, logs=None):
    """The same trace a real study gets, computed from the synthetic inputs, plus findings and a demo marker."""
    key = id(catalog)
    if key not in _CACHE:
        _CACHE[key] = build(catalog)
    demo = _CACHE[key]
    result = trace.study_trace(demo['snapshot'], lambda message_id: demo['dicom'], catalog, lineage, False,
                               logs=logs if getattr(logs, '_built', False) else None, events=demo['events'])
    result['demo'] = True
    result['demo_note'] = (f"Demo data: a synthetic study processed by the real translator {demo['translator']}. The DICOM file, processing "
                           'states and runtime events are invented; no patient data exists.')
    result['findings'] = investigate.findings(result)
    return result
