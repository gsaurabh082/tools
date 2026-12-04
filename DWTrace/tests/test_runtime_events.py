import json
from types import SimpleNamespace
from app import trace
from app.runtime_events import RuntimeEvents, study_ref
from tests.test_dicom import sample
from tests.test_trace import MAPPINGS

UID = '1.2.840.99.1'


def event(id, element='kvp', tag='00180060', outcome='found', ref=None, ts='2026-10-30T10:00:00Z', **extra):
    return json.dumps(dict({'v': 1, 'event_id': id, 'ts': ts, 'study_ref': ref or study_ref(UID, 'pepper'), 'translator': 'KNOWN',
                            'element': element, 'tag_path': tag, 'vr': 'DS', 'source': 'tag', 'scope': 'element', 'outcome': outcome,
                            'count': int(outcome == 'found')}, **extra))


def write(directory, name, lines, tail=''):
    (directory / name).write_text('\n'.join(lines) + '\n' + tail, encoding='utf-8')


def test_study_ref_is_stable_and_salted():
    assert study_ref(UID, 'pepper') == '8dee64798bcc0914'  # same value the Java recorder writes for this salt/UID
    assert study_ref(UID, 'other') != study_ref(UID, 'pepper')
    assert study_ref(None) is None


def test_reader_tolerates_duplicates_partial_lines_and_disorder(tmp_path):
    write(tmp_path, 'tag-trace-2026-10-30.jsonl',
          [event('a', ts='2026-10-30T11:00:00Z'), event('a'), 'not json', event('b', outcome='empty', ts='2026-10-30T09:00:00Z'),
           json.dumps({'type': 'health', 'dropped': 3})], tail='{"event_id":"partial","ele')
    events = RuntimeEvents(tmp_path, 'pepper')
    cov = events.coverage()
    assert (cov['events'], cov['duplicates_ignored'], cov['unreadable_lines']) == (2, 1, 2)
    assert cov['first_event'] == '2026-10-30T09:00:00Z' and cov['last_event'] == '2026-10-30T11:00:00Z'
    summary = events.study_summary(UID)
    assert summary['status'] == 'Observed' and summary['tags']['00180060']['reads'] == 2
    assert summary['tags']['00180060']['found'] == 1 and summary['tags']['00180060']['empty'] == 1


def test_refresh_picks_up_new_events_and_new_files(tmp_path):
    events = RuntimeEvents(tmp_path, 'pepper')
    assert events.coverage()['status'] == 'No events found'
    write(tmp_path, 'tag-trace-2026-10-30.jsonl', [event('a')])
    assert events.coverage()['events'] == 1
    write(tmp_path, 'tag-trace-2026-10-31.jsonl', [event('b', element='other', tag='00200011')])
    assert events.coverage()['events'] == 2 and events.coverage()['files'] == 2


def test_unconfigured_and_unseen_studies_are_unknown_not_zero(tmp_path):
    assert RuntimeEvents('').coverage()['status'] == 'Unknown'
    assert RuntimeEvents('').study_summary(UID)['status'] == 'Unknown'
    write(tmp_path, 'tag-trace-2026-10-30.jsonl', [event('a', ref='deadbeefdeadbeef')])
    other = RuntimeEvents(tmp_path, 'pepper').study_summary(UID)
    assert other['status'] == 'Unknown' and 'tracing may have been off' in other['reason']


def test_raw_identifier_installations_match_on_the_uid(tmp_path):
    write(tmp_path, 'tag-trace-2026-10-30.jsonl', [event('a', ref=UID)])
    assert RuntimeEvents(tmp_path, '').study_summary(UID)['status'] == 'Observed'


def test_trace_labels_observed_unobserved_and_unknown(tmp_path):
    write(tmp_path, 'tag-trace-2026-10-30.jsonl', [event('a'), event('b', element='ghost', tag='00189999', outcome='empty'),
                                                   event('c', element='derived', tag=None, source='formula')])
    catalog = SimpleNamespace(translators={1: {'ID': 1, 'CODE': 'KNOWN'}}, mappings=lambda key: MAPPINGS)
    msg = [{'ID': 1, 'MESSAGE_TYPE': 'DICOM-RAW', 'TRANSLATOR_CODE': 'KNOWN', 'PROCESSING_STAGE': 'DONE', 'PROCESSING_RETURN_CODE': 0}]
    snapshot = {'study': {'ID': 5, 'MODALITY': 'CT', 'STUDY_INSTANCE_UID': UID}, 'messages': msg}
    result = trace.study_trace(snapshot, lambda mid: sample(), catalog, SimpleNamespace(by_id={}), events=RuntimeEvents(tmp_path, 'pepper'))
    rows = {t['key']: t for t in result['tags']}
    assert rows['00180060']['runtime']['label'] == 'Observed at runtime' and rows['00180060']['runtime']['reads'] == 1
    assert rows['00081115/0020000E']['runtime']['label'] == 'No read event recorded'
    runtime = result['runtime']
    assert runtime['status'] == 'Observed' and runtime['tags_observed'] == 1
    assert [t['key'] for t in runtime['attempted_not_in_payload']] == ['00189999']
    assert runtime['formula_reads'][0]['elements'] == ['derived']
    unknown = trace.study_trace(snapshot, lambda mid: sample(), catalog, SimpleNamespace(by_id={}))
    assert unknown['runtime']['status'] == 'Unknown' and all(t['runtime']['label'] == 'Unknown' for t in unknown['tags'])
