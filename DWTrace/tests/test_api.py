import json
from fastapi.testclient import TestClient
from app.main import app


def test_source_api_and_unknown_ids():
    with TestClient(app) as client:
        assert client.get('/').status_code == 200
        assert client.get('/api/health').json()['status'] == 'ready'
        prepared = client.get('/api/customer/answers').json()
        assert [answer['id'] for answer in prepared['answers']] == ['arrived', 'used_for', 'stored', 'missing']
        assert client.get('/api/customer/answers?translator_id=-1').status_code == 404
        assert client.get('/api/translators/-999').status_code == 404
        assert client.get('/api/evidence/../../.env').status_code == 404
        assert client.get('/api/health', headers={'host': 'untrusted.invalid'}).status_code == 400
        assert client.get('/api/health').headers['cache-control'] == 'no-store'
        assert client.post('/api/assistant', json={'question':'a'}).status_code == 422
        payload = {'host': 'bad host', 'port': -1, 'user': 'reader', 'password': 'must-not-echo'}
        invalid = client.post('/api/database/connect', json=payload)
        assert invalid.status_code == 422
        assert 'must-not-echo' not in invalid.text
        settings = client.get('/api/database/config').json()
        assert 'password' not in settings
        listing = client.get('/api/algorithm-catalog').json()
        if listing:
            detail = client.get('/api/algorithm-catalog/' + listing[0]['id'])
            assert detail.status_code == 200
            assert 'coverage' in detail.json()
        assert client.get('/api/algorithm-catalog/nonexistent').status_code == 404


def test_assistant_context_has_no_database_access(monkeypatch):
    import app.assistant as assistant
    from app.sql_catalog import Catalog
    from app.source_evidence import SourceEvidence
    from app.config import DICTIONARIES_ROOT
    monkeypatch.setenv('DWTRACE_LLM_BASE_URL', 'https://model.invalid/v1')
    monkeypatch.setenv('DWTRACE_LLM_MODEL', 'test')
    calls = []

    class Response:
        def raise_for_status(self): pass
        def json(self): return {'choices':[{'message':{'content':'Evidence explanation [duke]'}}]}

    def post(*args, **kwargs):
        calls.append(kwargs['json'])
        return Response()

    monkeypatch.setattr(assistant.httpx, 'post', post)
    result = assistant.answer('Duke computation inputs', Catalog(DICTIONARIES_ROOT), SourceEvidence(), 4, True)
    assert result['citations']
    import json
    content = json.loads(calls[0]['messages'][1]['content'])
    assert set(content) == {'question', 'evidence'}
    assert all(set(r) == {'id','title','path','line','excerpt'} for r in content['evidence'])


def test_evidence_summary_mode_sends_prepared_evidence_without_tools(monkeypatch):
    from app import llm_settings, model_agent
    monkeypatch.setattr(llm_settings, 'current', lambda: llm_settings.Settings(
        'http://model.invalid/v1', 'test', enabled=True, mode='summary'))
    calls = []
    class Response:
        def raise_for_status(self): pass
        def json(self): return {'choices': [{'message': {'content': 'Prepared explanation.'}}]}
    monkeypatch.setattr(model_agent.httpx, 'post', lambda *args, **kwargs: calls.append(kwargs['json']) or Response())
    with TestClient(app) as client:
        result = client.post('/api/assistant', json={'question': 'What arrived?', 'use_llm': True,
                                                     'translator_id': 4}).json()
    assert result['mode'] == 'Evidence summary (no tool calls)'
    assert result['tool_calls'] == []
    assert 'tools' not in calls[0]
    content = json.loads(calls[0]['messages'][1]['content'])
    assert len(content['evidence']['prepared_answers']) == 4


def test_customer_answers_use_study_observations(monkeypatch):
    from app import customer
    snapshot = {'translator_codes': [], 'messages': [{'ID': 1}], 'series': [], 'results': {},
                'study': {'ID': 77, 'MODALITY': 'CT'}, 'truncated': False, 'limitations': []}
    monkeypatch.setattr(customer.database, 'study_snapshot', lambda study_id: snapshot)
    with TestClient(app) as client:
        result = client.get('/api/customer/answers?study_id=77').json()
    answers = {item['id']: item for item in result['answers']}
    assert len(answers) == 4
    assert '1 retained DICOM messages' in answers['arrived']['answer']
    assert 'does not prove' in answers['missing']['answer']
