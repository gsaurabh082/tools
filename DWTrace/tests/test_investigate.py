import csv
import io
import json
from types import SimpleNamespace
import pytest
from fastapi.testclient import TestClient
from app import demo, investigate
from app.main import app
from app.runtime_events import RuntimeEvents


def trace_result(**over):
    """A small hand-made trace result in the real shape."""
    base = {
        'study_id': 7, 'messages_total': 2, 'messages_inspected': 2, 'truncated': False, 'limitations': ['Limit one.'], 'evidence_level': 'test',
        'messages': [
            {'id': 1, 'translator_code': 'T1', 'translator_resolved': True,
             'ingestion': {'state': 'Confirmed accepted', 'category': 'accepted', 'reason': 'Processed by translator'},
             'selection': {'status': 'Configured', 'candidate_translators': ['T1'], 'recorded_agreement': 'Recorded translator is among the configured candidates'}},
            {'id': 2, 'translator_code': 'T1', 'translator_resolved': True,
             'ingestion': {'state': 'Confirmed discarded', 'category': 'discarded', 'reason': 'Duplicate of an already stored DICOM object'},
             'selection': {'status': 'Unresolved', 'candidate_translators': ['T1', 'T2'], 'recorded_agreement': None}}],
        'ingestion': {'states': {'Confirmed accepted': 1, 'Confirmed discarded': 1, 'Status unknown': 0}},
        'tags': [
            {'key': '00180060', 'tag': '00180060', 'name': 'KVP', 'vr': 'DS', 'messages': [1, 2], 'status': 'Configured: extracted into a model field',
             'rules': [{'field': 'kvp', 'role': 'extracted'}], 'computations': ['Water equivalent'], 'storage': ['CT_SERIE.KVP'],
             'runtime': {'label': 'Observed at runtime', 'reads': 2, 'found': 2, 'empty': 0, 'elements': ['kvp']}},
            {'key': '00081010', 'tag': '00081010', 'name': 'Station Name', 'vr': 'LO', 'messages': [1], 'status': investigate.STATUS_UNMAPPED,
             'rules': [], 'computations': [], 'storage': [], 'runtime': {'label': 'No read event recorded', 'detail': 'traced, not read'}}],
        'expected_but_absent': [{'field': 'exposure', 'path': '00189999', 'kind': 'DICOM tag', 'owner': 'T1', 'inherited': False, 'absent_in': [1]}],
        'runtime': {'status': 'Observed', 'reason': '', 'events': 4, 'tags_observed': 1,
                    'attempted_not_in_payload': [{'key': '00189999', 'tag_path': '00189999', 'elements': ['exposure'], 'reads': 1, 'found': 0, 'empty': 1,
                                                  'translators': ['T1']}], 'formula_reads': []},
        'runtime_ingestion': {'status': 'Observed', 'events': [{'decision': 'created', 'reason': 'ok', 'counts': {'expected': 12, 'stored': 10, 'missing': 2}},
                                                              {'decision': 'duplicates_removed', 'reason': 'too_many_objects', 'counts': {'removed': 3}}]}}
    base.update(over)
    return base


# ---- findings
def test_findings_put_attention_first_and_explain_next_steps():
    found = investigate.findings(trace_result())
    assert found[0]['severity'] == 'attention'
    titles = ' | '.join(f['title'] for f in found)
    assert '1 of 2 messages were discarded' in titles
    assert '1 tag(s) were read at runtime but are not in the retained payloads' in titles
    assert 'created with 2 image(s) missing' in titles
    assert any(f['severity'] == 'info' and 'ambiguous' in f['title'] for f in found)
    assert all(f['severity'] in ('attention', 'info', 'ok') for f in found)
    order = [investigate.SEVERITY_ORDER[f['severity']] for f in found]
    assert order == sorted(order)


def test_findings_say_ok_only_when_there_is_nothing_to_flag_and_never_confuse_unknown_with_fine():
    clean = trace_result(messages=[trace_result()['messages'][0]], expected_but_absent=[], tags=[], runtime_ingestion={'status': 'Unknown', 'events': []},
                         runtime={'status': 'Unknown', 'reason': 'agent not attached', 'attempted_not_in_payload': []})
    found = investigate.findings(clean)
    assert [f['severity'] for f in found] == ['info', 'ok']
    assert 'No runtime events' in found[0]['title'] and 'Unknown is not the same as fine' in found[1]['detail']


def test_findings_flag_errors_unknown_translators_and_a_recorded_translator_outside_the_candidates():
    result = trace_result()
    result['messages'][0].update(translator_resolved=False)
    result['messages'][1]['ingestion'] = {'state': 'Status unknown', 'category': 'errored', 'reason': 'No translator is defined'}
    result['messages'][1]['selection'] = {'status': 'Unresolved', 'candidate_translators': ['T9'], 'recorded_agreement': 'Recorded translator is NOT among the configured candidates'}
    text = ' | '.join(f['title'] for f in investigate.findings(result))
    assert 'ended in an error' in text and 'not in the local dictionary' in text and 'not among the configured candidates' in text


# ---- why
def test_why_diagnoses_a_rule_for_an_absent_tag_confirmed_by_an_empty_read():
    answer = investigate.why(trace_result(), '(0018,9999)')
    match = answer['matches'][0]
    assert match['path'] == '00189999' and match['steps'][1]['answer'] == 'No'
    assert 'rule expects this tag' in match['conclusion'] and 'agent confirms' in match['conclusion']
    assert [s['evidence'] for s in match['steps'][:3]] == ['Configured', 'Stored', 'Observed at runtime']


def test_why_by_field_name_and_by_tag_agree_for_a_present_tag():
    by_tag = investigate.why(trace_result(), '00180060')['matches'][0]
    by_name = investigate.why(trace_result(), 'KVP')['matches'][0]
    assert by_tag['path'] == by_name['path'] == '00180060'
    assert by_tag['conclusion'].startswith('Read as configured')
    assert 'Water equivalent' in by_tag['steps'][3]['detail'] and 'CT_SERIE.KVP' in by_tag['steps'][4]['detail']


def test_why_present_unmapped_and_unknown_runtime_and_no_match():
    unmapped = investigate.why(trace_result(), 'station')['matches'][0]
    assert 'not an input' in unmapped['conclusion']
    result = trace_result()
    result['tags'][0]['runtime'] = {'label': 'Unknown', 'detail': 'no events'}
    result['runtime'] = {'status': 'Unknown', 'reason': 'no events', 'attempted_not_in_payload': []}
    unknown = investigate.why(result, 'kvp')['matches'][0]
    assert 'cannot be confirmed' in unknown['conclusion'] and unknown['steps'][2]['answer'] == 'Unknown'
    nothing = investigate.why(trace_result(), 'nonexistent thing')
    assert nothing['matches'] == [] and 'No rule, stored tag or runtime read matches' in nothing['conclusion']


def test_why_prefers_an_exact_name_over_substring_matches():
    result = trace_result()
    result['tags'].append({'key': '00180061', 'tag': '00180061', 'name': 'Other', 'vr': 'DS', 'messages': [1], 'status': 'x',
                           'rules': [{'field': 'kvp extra', 'role': 'extracted'}], 'computations': [], 'storage': [], 'runtime': None})
    assert [m['path'] for m in investigate.why(result, 'kvp')['matches']] == ['00180060']
    assert len(investigate.why(result, 'kv')['matches']) == 2


# ---- compare
def test_compare_reports_the_differences_that_explain_a_different_outcome():
    a = trace_result()
    b = trace_result()
    b['tags'] = [b['tags'][0]]
    b['tags'][0]['rules'] = [{'field': 'kvpAlt', 'role': 'extracted'}]
    b['tags'][0]['runtime'] = {'label': 'Unknown'}
    b['messages'][0]['translator_code'] = 'T2'
    b['ingestion'] = {'states': {'Confirmed accepted': 2, 'Confirmed discarded': 0}}
    out = investigate.compare(a, b, 'A', 'B')
    assert [t['key'] for t in out['only_a']] == ['00081010'] and out['only_b'] == []
    assert out['rule_differences'][0]['A'] == ['kvp'] and out['rule_differences'][0]['B'] == ['kvpAlt']
    assert out['runtime_differences'][0]['B'] == 'Unknown'
    text = ' '.join(out['summary'])
    assert 'Different translators' in text and 'Ingestion outcomes differ' in text
    same = investigate.compare(a, a, 'A', 'B')
    assert same['summary'] == ['No differences found in translators, ingestion outcomes, tags, rules or runtime evidence.']


# ---- exports
def test_csv_export_is_safe_and_hides_sample_values():
    result = trace_result()
    result['tags'][0]['name'] = '=HYPERLINK("http://x")'
    text = investigate.to_csv(result)
    rows = list(csv.reader(io.StringIO(text.lstrip('﻿'))))
    assert rows[0] == investigate.CSV_COLUMNS and len(rows) == 3
    assert rows[1][1].startswith("'=")  # formula injection guard
    assert 'sample' not in text.lower()


def test_markdown_and_html_exports_respect_the_audience():
    result = trace_result()
    technical = investigate.to_markdown(result, 'technical')
    customer = investigate.to_markdown(result, 'customer')
    assert 'Study 7' in technical and 'Study 7' not in customer and 'omitted' in customer
    page = investigate.to_html(result, 'customer')
    assert page.startswith('<!doctype html>') and 'Selected study' in page and 'Study 7' not in page
    assert '<script' not in page
    injected = trace_result()
    injected['tags'][0]['name'] = '<img src=x onerror=alert(1)>'
    assert '<img src=x' not in investigate.to_html(injected) and '&lt;img' in investigate.to_html(injected)
    assert '\\|' in investigate.to_markdown(trace_result(expected_but_absent=[{'field': 'a|b', 'path': '1'}]))


# ---- impact
def test_impact_covers_inheritance_and_ignores_children_that_override():
    catalog = SimpleNamespace(
        translators={1: {'ID': 1, 'CODE': 'PARENT', 'MODALITY': 'CT', 'CONSTRUCTOR': 'GE', 'MODEL': None},
                     2: {'ID': 2, 'CODE': 'CHILD', 'MODALITY': 'CT', 'CONSTRUCTOR': 'GE', 'MODEL': 'X'},
                     3: {'ID': 3, 'CODE': 'OVERRIDER', 'MODALITY': 'CT', 'CONSTRUCTOR': 'GE', 'MODEL': 'Y'}},
        by_translator={1: [{'ELEMENT_NAME': 'kvp'}], 2: [], 3: [{'ELEMENT_NAME': 'kvp'}]})
    chains = {1: [1], 2: [2, 1], 3: [3, 1]}
    catalog.chain = lambda key: [catalog.translators[i] for i in chains[key]]
    catalog.find = lambda code: next((t for t in catalog.translators.values() if t['CODE'] == code), None)
    lineage = SimpleNamespace(rows=[{'id': 1, 'name': 'kvp', 'path': '00180060', 'owner': 'PARENT', 'computations': [{'label': 'Calc'}],
                                      'storage': [{'table': 'CT', 'column': 'KVP'}]}, {'id': 'direct:x', 'name': 'x', 'path': '00180060', 'owner': 'z',
                                                                                         'computations': [], 'storage': []}])
    logs = SimpleNamespace(for_fields=lambda fields, key, limit=10: [{'class': 'C', 'line': 1, 'level': 'debug', 'message': 'kvp'}])
    out = investigate.impact(catalog, lineage, logs, None, '(0018,0060)')
    assert out['rules'] == 1 and out['fields'] == ['kvp']
    assert [t['code'] for t in out['translators']] == ['CHILD', 'PARENT'] and out['affected_translators'] == 2
    assert out['algorithms'] == ['Calc'] and out['storage'] == ['CT.KVP'] and out['log_statements'][0]['class'] == 'C'
    assert out['by_modality'] == {'CT': 2} and 'configured' in out['note'].lower()
    assert out['runtime'] is None and out['evidence']['runtime'].startswith('Unknown')


def test_impact_includes_runtime_reads_when_events_exist(tmp_path):
    (tmp_path / 'tag-trace-1.jsonl').write_text(json.dumps({'v': 1, 'event_id': 'a', 'study_ref': 's1', 'element': 'kvp', 'tag_path': '00180060',
                                                            'outcome': 'found', 'ts': '2026-01-01T00:00:00Z'}) + '\n', encoding='utf-8')
    events = RuntimeEvents(tmp_path, 'x')
    usage = events.tag_usage('(0018,0060)'.replace('(', '').replace(')', '').replace(',', ''))
    assert usage['studies'] == 1 and usage['found'] == 1 and events.tag_usage('FFFFFFFF') is None


# ---- demo and routes
@pytest.fixture(scope='module')
def client():
    with TestClient(app) as c:
        yield c


def test_demo_study_is_synthetic_complete_and_uses_a_real_translator(client):
    result = client.get('/api/investigate/demo/trace').json()
    assert result['demo'] is True and 'no patient data' in result['demo_note']
    assert result['ingestion']['states']['Confirmed accepted'] == 1 and result['ingestion']['states']['Confirmed discarded'] == 1
    assert result['runtime']['status'] == 'Observed' and result['runtime_ingestion']['status'] == 'Observed'
    assert result['runtime']['attempted_not_in_payload'], 'the demo includes tags read at runtime but absent from the file'
    assert {f['severity'] for f in result['findings']} >= {'attention', 'info'}
    assert result['messages'][0]['translator_resolved'] is True


def test_demo_dicom_contains_no_identifying_tags():
    from app.dicom_inspector import inspect_dicom
    from app.sql_catalog import Catalog
    from app.config import DICTIONARIES_ROOT
    built = demo.build(Catalog(DICTIONARIES_ROOT))
    tags = {t['tag'] for t in inspect_dicom(built['dicom'], reveal=True)['tags']}
    assert not any(t.startswith('0010') for t in tags)
    assert '7FE00010' not in tags


def test_routes_why_export_compare_impact_diagnostics_for_the_demo(client):
    why = client.get('/api/investigate/demo/why', params={'q': '00080060'})
    assert why.status_code == 200 and why.json()['matches']
    assert client.get('/api/investigate/demo/why', params={'q': 'x'}).status_code == 422  # too short
    csv_response = client.get('/api/investigate/demo/export', params={'format': 'csv'})
    assert csv_response.headers['content-type'].startswith('text/csv') and 'attachment' in csv_response.headers['content-disposition']
    assert client.get('/api/investigate/demo/export', params={'format': 'html', 'audience': 'customer'}).text.startswith('<!doctype html>')
    assert 'findings' in client.get('/api/investigate/demo/export', params={'format': 'json'}).json()
    assert client.get('/api/investigate/demo/export', params={'format': 'exe'}).status_code == 422
    assert client.get('/api/investigate/compare', params={'a': 'demo', 'b': 'demo'}).status_code == 422
    impact = client.get('/api/investigate/impact', params={'q': '00180060'}).json()
    assert impact['rules'] > 0 and impact['affected_translators'] > 0
    checks = client.get('/api/investigate/diagnostics', params={'database': 'false'}).json()
    assert {c['id'] for c in checks['checks']} >= {'dictionary', 'source', 'agent_jar', 'events', 'salt'}
    assert all(c['status'] in ('ok', 'warn', 'fail') for c in checks['checks'])


def test_routes_reject_bad_references_and_unknown_studies(client, monkeypatch):
    assert client.get('/api/investigate/abc/trace').status_code == 422
    assert client.get('/api/investigate/0/trace').status_code == 422
    from app import database
    monkeypatch.setattr(database, 'study_snapshot', lambda study_id: None)
    assert client.get('/api/investigate/987654321/trace').status_code == 404


def test_compare_uses_two_real_references(client, monkeypatch):
    from app import database, investigate_routes
    investigate_routes._cache.clear()
    snapshot = {'study': {'ID': 5, 'MODALITY': 'CT', 'STUDY_INSTANCE_UID': '1.2.3'},
                'messages': [{'ID': 1, 'MESSAGE_TYPE': 'DICOM-RAW', 'TRANSLATOR_CODE': 'NOPE', 'PROCESSING_STAGE': 'IGNORED',
                              'PROCESSING_RETURN_CODE': 'IGNORED_BY_AO', 'MANUFACTURERS_MODEL_NAME': None}]}
    monkeypatch.setattr(database, 'study_snapshot', lambda study_id: snapshot)
    monkeypatch.setattr(database, 'message_bytes', lambda message_id: demo.build.__globals__['_dicom']([]))
    out = client.get('/api/investigate/compare', params={'a': 'demo', 'b': '5'})
    assert out.status_code == 200
    body = out.json()
    assert body['a']['label'] == 'Study demo' and body['b']['translators'] == ['NOPE']
    assert any('Different translators' in line for line in body['summary'])


def test_investigation_results_never_carry_attribute_values(client):
    for fmt in ('json',):
        body = client.get('/api/investigate/demo/export', params={'format': fmt}).text
        assert '"sample"' not in body
    assert all('sample' not in t for t in client.get('/api/investigate/demo/trace').json()['tags'])


# ---- regressions found by running against a real DoseWatch database
def test_a_study_with_no_stored_messages_is_not_reported_as_fine():
    empty = trace_result(messages=[], tags=[], expected_but_absent=[], messages_total=0, messages_inspected=0,
                         runtime={'status': 'Unknown', 'reason': 'none', 'attempted_not_in_payload': []}, runtime_ingestion={'status': 'Unknown', 'events': []})
    found = investigate.findings(empty)
    assert [f['title'] for f in found if f['severity'] == 'info'][-1] == 'No DICOM messages are stored for this study'
    assert found[-1]['title'] == 'No DICOM messages are stored for this study'
    assert not any(f['severity'] == 'ok' for f in found)


def test_messages_without_a_recorded_translator_use_the_study_translator_and_say_so():
    from app import trace
    from tests.test_dicom import sample
    from tests.test_trace import MAPPINGS
    catalog = SimpleNamespace(translators={1: {'ID': 1, 'CODE': 'STUDY_TRANSLATOR'}}, mappings=lambda key: MAPPINGS, selection={})
    msgs = [{'ID': 1, 'MESSAGE_TYPE': 'DICOM-RAW', 'TRANSLATOR_CODE': None, 'PROCESSING_STAGE': 'PROCESSED',
             'PROCESSING_RETURN_CODE': 'PROCESSED_BY_TRANSLATOR'}]
    snapshot = {'study': {'ID': 5, 'MODALITY': 'CT'}, 'messages': msgs, 'primary_translator_code': 'STUDY_TRANSLATOR'}
    result = trace.study_trace(snapshot, lambda mid: sample(), catalog, SimpleNamespace(by_id={}))
    message = result['messages'][0]
    assert message['translator_code'] == 'STUDY_TRANSLATOR' and message['translator_source'] == 'study' and message['translator_resolved'] is True
    assert any(t['rules'] for t in result['tags']), 'rules must be matched through the study translator'
    titles = ' | '.join(f['title'] for f in investigate.findings(result))
    assert "record no translator; the study's translator STUDY_TRANSLATOR was used" in titles
    assert 'not in the local dictionary' not in titles
    no_translator = trace.study_trace({**snapshot, 'primary_translator_code': None}, lambda mid: sample(), catalog, SimpleNamespace(by_id={}))
    assert no_translator['messages'][0]['translator_source'] == 'none'
    assert 'record no translator' in ' | '.join(f['title'] for f in investigate.findings(no_translator))


def test_a_recorded_translator_missing_from_the_dictionary_is_still_flagged_by_name():
    result = trace_result()
    result['messages'][0].update(translator_code='GONE_TRANSLATOR', translator_resolved=False, translator_source='message')
    titles = ' | '.join(f['title'] for f in investigate.findings(result))
    assert 'GONE_TRANSLATOR' in titles and 'not in the local dictionary' in titles


def test_payloads_are_fetched_over_a_single_connection(monkeypatch):
    from contextlib import contextmanager
    from app import database
    opened = []

    @contextmanager
    def fake_connection(settings=None):
        opened.append(1)
        yield 'db'

    def fake_rows(db, sql, params=()):
        mid = params[0]
        if 'OCTET_LENGTH' in sql:
            return [] if mid == 3 else [{'size': 0 if mid == 2 else 10}]
        return [{'MESSAGE_DATA': b'payload-%d' % mid}]
    monkeypatch.setattr(database, 'connection', fake_connection)
    monkeypatch.setattr(database, 'rows', fake_rows)
    found = database.message_payloads([1, 2, 3])
    assert len(opened) == 1
    assert found[1] == b'payload-1'
    assert isinstance(found[2], ValueError) and 'empty' in str(found[2])
    assert isinstance(found[3], ValueError) and 'unavailable' in str(found[3])


def test_log_lookup_by_tag_uses_the_index_for_both_notations_and_caches(tmp_path):
    from app.log_index import LogIndex
    src = tmp_path / 'root' / 'A.java'
    src.parent.mkdir()
    src.write_text('class A { void f(){ log.warn("Missing 0018,0060 value"); log.info("raw 00180060 here"); log.debug("unrelated"); '
                   'log.debug("series number is " + x); } }')
    index = LogIndex([src.parent])
    hits = index.for_fields([], '00180060', limit=5)
    assert sorted(h['message'] for h in hits) == ['Missing 0018,0060 value', 'raw 00180060 here']
    assert index.for_fields([], '00180060', limit=5) is index.for_fields([], '00180060', limit=5)
    assert [h['message'] for h in index.for_fields(['series number'], '', limit=5)] == ['series number is']
    assert index.for_fields([], '', limit=5) == [] and index.for_fields([], '12345678', limit=5) == []
