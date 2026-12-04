from types import SimpleNamespace
from app import trace
from app.log_index import LogIndex
from tests.test_dicom import sample


def rule(id, name, path, **extra):
    base = {'id': id, 'name': name, 'path': path, 'kind': 'DICOM tag', 'formula': None, 'dependencies': [], 'owner': 'T',
            'inherited': False, 'reference': None, 'control': None, 'evidence_id': f'element:{id}', 'cumulated': False, 'repeated': False}
    return dict(base, **extra)


MAPPINGS = [
    rule(1, 'kvp', '00180060'),
    rule(2, 'kvpAlias', '00180060'),                       # second rule on the same tag must not be dropped
    rule(3, 'series', '00081115/0020000e'),                # nested sequence path, index stripped on match
    rule(4, 'gated', '00200013', control='kvp'),           # kvp tag is also a control element
    rule(5, 'derived', None, formula='<kvp>*2', dependencies=['kvp'], kind='formula'),
    rule(6, 'missingField', '00189999'),                   # configured but absent from payload
]


def test_all_rules_on_a_tag_and_roles_are_reported():
    inspected = trace.inspect_dicom(sample(), True)
    rows, expected = trace.trace_message(inspected, MAPPINGS, {})
    kvp = next(r for r in rows if r['key'] == '00180060')
    roles = {(x['field'], x['role']) for x in kvp['rules']}
    assert {('kvp', 'extracted'), ('kvpAlias', 'extracted'), ('gated', 'control'), ('derived', 'formula input')} <= roles
    assert kvp['status'].startswith('Configured: extracted')
    nested = next(r for r in rows if r['key'] == '00081115/0020000E')
    assert [x['field'] for x in nested['rules']] == ['series']
    assert {e['field'] for e in expected} == {'missingField', 'gated'}


def test_unmatched_tag_is_labelled_not_used():
    inspected = trace.inspect_dicom(sample())
    rows, _ = trace.trace_message(inspected, [], {})
    assert all(r['status'].startswith('Present in payload; no rule') for r in rows)


def test_study_trace_aggregates_messages_and_flags_unresolved_translator():
    catalog = SimpleNamespace(translators={1: {'ID': 1, 'CODE': 'KNOWN'}}, mappings=lambda key: MAPPINGS)
    lineage = SimpleNamespace(by_id={})
    messages = [{'ID': i, 'MESSAGE_TYPE': 'CT', 'TRANSLATOR_CODE': code, 'PROCESSING_STAGE': 'DONE', 'PROCESSING_RETURN_CODE': 0}
                for i, code in ((10, 'KNOWN'), (11, 'UNKNOWN'))]
    result = trace.study_trace({'study': {'ID': 5}, 'messages': messages}, lambda mid: sample(), catalog, lineage, limit=2)
    kvp = next(t for t in result['tags'] if t['key'] == '00180060')
    assert kvp['messages'] == [10, 11] and kvp['rules']
    assert result['messages'][1]['translator_resolved'] is False
    assert any('not in the local dictionary' in n for n in result['notes'])
    assert [e['absent_in'] for e in result['expected_but_absent'] if e['field'] == 'missingField'] == [[10]]
    assert 'Present in payload; no rule or source reference found' in result['summary']


def test_trace_includes_selection_directives_and_logs():
    from app.log_index import LogIndex
    catalog = SimpleNamespace(translators={1: {'ID': 1, 'CODE': 'KNOWN'}}, mappings=lambda key: MAPPINGS + [rule(9, '@Translator List', None, formula='X')],
                              selection={'sdm_dcm_mapping': [], 'supported_device_model': [], 'translator_configuration': []})
    class Logs:
        def for_fields(self, fields, key, limit=5):
            return [{'class': 'C', 'line': 1, 'level': 'debug', 'message': 'kvp', 'file': 'f'}] if 'kvp' in fields else []
    msg = [{'ID': 1, 'MESSAGE_TYPE': 'DICOM-RAW', 'TRANSLATOR_CODE': 'KNOWN', 'PROCESSING_STAGE': 'DONE', 'PROCESSING_RETURN_CODE': 0,
            'MANUFACTURERS_MODEL_NAME': 'Nope'}]
    result = trace.study_trace({'study': {'ID': 5, 'MODALITY': 'CT'}, 'messages': msg}, lambda mid: sample(), catalog, SimpleNamespace(by_id={}), logs=Logs())
    assert result['messages'][0]['selection']['status'] == 'Unresolved'
    assert [d['directive'] for d in result['messages'][0]['directives']] == ['@Translator List']
    assert next(t for t in result['tags'] if t['key'] == '00180060')['logs']


def test_log_index_extracts_levels_and_messages(tmp_path):
    src = tmp_path / 'root' / 'A.java'
    src.parent.mkdir()
    src.write_text('class A { void f(){ LOGGER.debug("Applying tag " + tagPath + " gives: " + ret); log.warn("Missing 0018,0060 value"); } }')
    index = LogIndex([src.parent])
    assert index.search('applying tag')['rows'][0]['level'] == 'debug'
    assert index.for_fields([], '00180060')[0]['level'] == 'warn'


def test_selection_resolution_is_honest_about_ambiguity():
    from app import selection
    catalog = SimpleNamespace(translators={1: {'CODE': 'A'}, 2: {'CODE': 'B'}}, selection={
        'sdm_dcm_mapping': [{'sdm_key': 7, 'manufacturer': 'GE', 'manufacturers_model_name': 'Dev', 'device_observer_model_name': None}],
        'supported_device_model': [{'ID': 7, 'NAME': 'Dev', 'DEVICE_TYPE': 'CT'}],
        'translator_configuration': [dict(sdm_key=7, modality='CT (CT)', software_versions='*', device_characteristics='', integration_mode_key=i,
            contrast=False, primary_datatype='RAW', primary_translator_key=i, primary_image_translator_key=None, secondary_datatype=None,
            secondary_translator_key=None, secondary_image_translator_key=None, tertiary_datatype=None, tertiary_translator_key=None,
            tertiary_image_translator_key=None, screenshot_translator_key=None, comment='', _line=1) for i in (1, 2)]})
    ambiguous = selection.resolve(catalog, 'dev', 'CT', 'DICOM-RAW', recorded='A')
    assert ambiguous['status'] == 'Unresolved' and ambiguous['candidate_translators'] == ['A', 'B']
    assert 'among the configured' in ambiguous['recorded_agreement']
    catalog.selection['translator_configuration'].pop()
    assert selection.resolve(catalog, 'Dev', 'CT', 'DICOM-RAW')['status'] == 'Configured'
    assert selection.resolve(catalog, 'Unknown', 'CT', 'DICOM-RAW')['status'] == 'Unresolved'
