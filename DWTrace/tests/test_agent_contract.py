"""Contract between the DWTrace Java agent (agent/) and the Python reader, using files the agent really wrote.

tests/fixtures/agent-output was produced by running agent/src/test/.../Driver in a JVM with the built agent jar
(salt "pepper", study UID 1.2.840.99.1). Regenerate it by re-running the agent integration test setup if the schema changes.
"""
import shutil
from pathlib import Path
from types import SimpleNamespace
from app import trace
from app.runtime_events import RuntimeEvents
from tests.test_dicom import sample
from tests.test_trace import MAPPINGS

FIXTURES = Path(__file__).parent / 'fixtures' / 'agent-output'
UID = '1.2.840.99.1'


def events(tmp_path):
    for f in FIXTURES.glob('*.jsonl'):
        shutil.copy(f, tmp_path / f.name)
    return RuntimeEvents(tmp_path, 'pepper')


def test_reader_accepts_real_agent_output_for_both_event_types(tmp_path):
    cov = events(tmp_path).coverage()
    assert cov['status'] == 'Collecting'
    assert cov['events'] == 6 and cov['ingestion_events'] == 9
    assert cov['unreadable_lines'] == 0 and cov['duplicates_ignored'] == 0
    assert cov['ingestion_studies'] == 1
    assert cov['system_level_ingestion'] == {
        'listener: rejected (storage_watermark_mbytes)': 1, 'listener: rejected (storage_watermark_percent)': 1,
        'listener: pixel_data_dropped (low_space_pixel_data)': 1}


def test_tag_events_match_the_study_by_salted_hash(tmp_path):
    summary = events(tmp_path).study_summary(UID)
    assert summary['status'] == 'Observed' and summary['events'] == 6
    assert summary['tags']['00200011']['elements'] == ['Items', 'Missing', 'Ref', 'Seq', 'Series Number']
    assert events(tmp_path).study_summary('9.9.9')['status'] == 'Unknown'
    assert RuntimeEvents(tmp_path, 'wrong-salt').study_summary(UID)['status'] == 'Unknown'


def test_ingestion_decisions_for_a_study(tmp_path):
    result = events(tmp_path).ingestion_for_study(UID)
    assert result['status'] == 'Observed'
    assert set(result['by_decision']) == {'filtered_out (fully_filtered)', 'duplicates_removed (too_many_objects)', 'created (ok)',
                                          'skipped (data_request_completed)', 'deferred (incomplete_study)'}
    assert result['by_decision']['deferred (incomplete_study)'] == 2  # redelivery 1 and 2; the repeat of 1 was never written
    created = next(e for e in result['events'] if e['decision'] == 'created')
    assert created['counts'] == {'expected': 12, 'stored': 10, 'missing': 2} and created['pre_commit'] is True
    assert all('assoc-1' not in str(e) and UID not in str(e) for e in result['events'])
    assert events(tmp_path).ingestion_for_study('9.9.9')['status'] == 'Unknown'


def test_redelivered_ingestion_decisions_are_counted_once(tmp_path):
    reader = events(tmp_path)
    line = (tmp_path / 'ingestion-trace-2026-10-30.jsonl').read_text(encoding='utf-8').splitlines()[0]
    with (tmp_path / 'ingestion-trace-2026-10-31.jsonl').open('w', encoding='utf-8') as handle:
        handle.write(line.replace('"event_id":"', '"event_id":"dup-') + '\n')
    cov = reader.coverage()
    assert cov['ingestion_events'] == 9 and cov['ingestion_repeats_ignored'] == 1


def test_study_trace_shows_runtime_ingestion_from_real_agent_files(tmp_path):
    catalog = SimpleNamespace(translators={1: {'ID': 1, 'CODE': 'KNOWN'}}, mappings=lambda key: MAPPINGS)
    msg = [{'ID': 1, 'MESSAGE_TYPE': 'DICOM-RAW', 'TRANSLATOR_CODE': 'KNOWN', 'PROCESSING_STAGE': 'PROCESSED',
            'PROCESSING_RETURN_CODE': 'PROCESSED_BY_TRANSLATOR'}]
    snapshot = {'study': {'ID': 5, 'MODALITY': 'CT', 'STUDY_INSTANCE_UID': UID}, 'messages': msg}
    result = trace.study_trace(snapshot, lambda mid: sample(), catalog, SimpleNamespace(by_id={}), events=events(tmp_path))
    assert result['runtime_ingestion']['status'] == 'Observed' and len(result['runtime_ingestion']['events']) == 6
    assert result['runtime']['status'] == 'Observed'
    unknown = trace.study_trace(snapshot, lambda mid: sample(), catalog, SimpleNamespace(by_id={}))
    assert unknown['runtime_ingestion']['status'] == 'Unknown'
