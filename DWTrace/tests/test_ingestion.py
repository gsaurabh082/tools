import re
from pathlib import Path
from types import SimpleNamespace
import pytest
from fastapi.testclient import TestClient
from app import ingestion, trace
from app.main import app
from tests.test_dicom import sample
from tests.test_trace import MAPPINGS

ENUM = Path.home() / 'project/dosewatch-all/commons/contract/src/main/java/com/serphydose/serphycommons/enums/processingstatus/ProcessingReturnCode.java'


def test_processed_is_accepted_and_ignored_is_discarded_with_reason():
    accepted = ingestion.classify('PROCESSED', 'PROCESSED_BY_TRANSLATOR')
    assert accepted['state'] == ingestion.ACCEPTED
    discarded = ingestion.classify('IGNORED', 'IGNORED_DUPLICATED_DICOM_OBJECT')
    assert discarded['state'] == ingestion.DISCARDED and 'Duplicate' in discarded['reason']
    assert ingestion.classify('IGNORED', 'IGNORED_SERIES_NUMBER')['state'] == ingestion.DISCARDED


def test_errors_and_in_progress_are_not_called_discarded():
    error = ingestion.classify('ERROR', 'ERROR_NO_TRANSLATOR_DEFINED')
    assert error['state'] == ingestion.UNKNOWN and error['category'] == 'errored' and 'not a discard' in error['detail']
    assert ingestion.classify('WAITING', 'WAITING_FOR_TRANSLATOR')['category'] == 'in progress'
    assert ingestion.classify('PROCESSING', 'PROCESSED_BY_AO')['state'] == ingestion.UNKNOWN


def test_missing_or_unrecognised_state_degrades_to_unknown():
    for stage, code in ((None, None), ('', ''), ('SOMETHING_NEW', 'NEW_CODE'), (None, 'IGNORED_BY_AO')):
        result = ingestion.classify(stage, code)
        assert result['state'] == ingestion.UNKNOWN and result['category'] == 'unclassified'
    assert ingestion.classify('IGNORED', 'IGNORED_FUTURE_REASON')['reason'] == 'Ignored future reason'


def test_summary_counts_every_state_and_labels_underivable_ones():
    summary = ingestion.summarize([{'PROCESSING_STAGE': 'PROCESSED', 'PROCESSING_RETURN_CODE': 'PROCESSED_BY_TRANSLATOR', 'MESSAGES': 7},
                                   {'PROCESSING_STAGE': 'IGNORED', 'PROCESSING_RETURN_CODE': 'IGNORED_BY_AO', 'MESSAGES': 2},
                                   {'PROCESSING_STAGE': 'ERROR', 'PROCESSING_RETURN_CODE': 'ERROR_ESB', 'MESSAGES': 1},
                                   {'PROCESSING_STAGE': None, 'PROCESSING_RETURN_CODE': None, 'MESSAGES': 3}])
    assert summary['total_messages'] == 13
    assert summary['states'] == {ingestion.ACCEPTED: 7, ingestion.DISCARDED: 2, ingestion.CONFIGURED: 0, ingestion.MISSING: 0, ingestion.UNKNOWN: 4}
    assert set(summary['not_derivable']) == {ingestion.CONFIGURED, ingestion.MISSING}
    assert summary['reasons'][0]['messages'] == 7


@pytest.mark.skipif(not ENUM.exists(), reason='DoseWatch source not available')
def test_every_java_return_code_is_classified_consistently_with_its_stage():
    """Drift guard: a new ProcessingReturnCode must not silently become accepted or discarded."""
    source = ENUM.read_text(encoding='utf-8')
    pairs = re.findall(r'^\s*([A-Z_]+)\(ProcessingStage\.([A-Z]+),', source, re.M)
    assert len(pairs) > 30
    for code, stage in pairs:
        result = ingestion.classify(stage, code)
        if stage == 'PROCESSED':
            assert result['state'] == ingestion.ACCEPTED, code
        elif stage == 'IGNORED':
            assert result['state'] == ingestion.DISCARDED, code
            assert code in ingestion.DISCARD_REASONS, f'{code} has no curated discard reason'
        else:
            assert result['state'] == ingestion.UNKNOWN, code
        if stage == 'ERROR' and not code.startswith('ERROR_DMS') and code not in ('ERROR_NO_LICENSE', 'ERROR_BLOCK_ROUTING',
                                                                              'ERROR_UNKNOWN_ROUTING', 'ERROR_UNKNOWN_PROCESSING_CLASS', 'ERROR_ROUTING'):
            assert code in ingestion.ERROR_REASONS, f'{code} has no curated error reason'


def test_study_trace_carries_per_message_and_aggregate_ingestion():
    catalog = SimpleNamespace(translators={1: {'ID': 1, 'CODE': 'KNOWN'}}, mappings=lambda key: MAPPINGS)
    msgs = [{'ID': i, 'MESSAGE_TYPE': 'DICOM-RAW', 'TRANSLATOR_CODE': 'KNOWN', 'PROCESSING_STAGE': stage, 'PROCESSING_RETURN_CODE': code}
            for i, (stage, code) in enumerate([('PROCESSED', 'PROCESSED_BY_TRANSLATOR'), ('IGNORED', 'IGNORED_DUPLICATED_DICOM_OBJECT'), (None, None)])]
    result = trace.study_trace({'study': {'ID': 5, 'MODALITY': 'CT'}, 'messages': msgs}, lambda mid: sample(), catalog, SimpleNamespace(by_id={}))
    assert [m['ingestion']['state'] for m in result['messages']] == [ingestion.ACCEPTED, ingestion.DISCARDED, ingestion.UNKNOWN]
    assert result['ingestion']['states'][ingestion.DISCARDED] == 1 and result['ingestion']['total_messages'] == 3


def test_ingestion_summary_endpoint_uses_database_counts(monkeypatch):
    from app import database
    monkeypatch.setattr(database, 'message_state_counts', lambda: [
        {'PROCESSING_STAGE': 'PROCESSED', 'PROCESSING_RETURN_CODE': 'PROCESSED_BY_TRANSLATOR', 'MESSAGES': 4}])
    with TestClient(app) as client:
        body = client.get('/api/ingestion/summary').json()
    assert body['states']['Confirmed accepted'] == 4 and body['total_messages'] == 4
