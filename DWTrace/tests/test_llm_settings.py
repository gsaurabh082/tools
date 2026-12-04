import json
import pytest
from app import llm_settings as llm


def test_endpoint_validation_and_key_isolation(monkeypatch):
    monkeypatch.setattr(llm, '_active', llm.Settings('http://localhost:1234/v1', 'model', 'secret', enabled=True))
    assert llm.candidate('http://localhost:1234/v1', 'model').api_key == 'secret'
    assert llm.candidate('http://localhost:5678/v1', 'model').api_key == ''
    with pytest.raises(ValueError):
        llm.candidate('http://user:secret@localhost/v1')
    assert 'secret' not in repr(llm.current())
    assert 'api_key' not in llm.public()


def test_model_discovery_and_test_use_no_study_context(monkeypatch):
    settings = llm.Settings('http://localhost:1234/v1', 'local-model')
    calls = []
    class Response:
        def __init__(self, data): self.data = data
        def raise_for_status(self): pass
        def json(self): return self.data
    monkeypatch.setattr(llm.httpx, 'get', lambda *a, **kw: Response({'data': [{'id': 'local-model'}]}))
    def post(*args, **kwargs):
        calls.append(kwargs['json'])
        return Response({'choices': [{'message': {'content': 'OK'}}]})
    monkeypatch.setattr(llm.httpx, 'post', post)
    assert llm.models(settings) == ['local-model']
    assert llm.test(settings)['connected']
    assert calls[0]['messages'] == [{'role': 'user', 'content': 'Reply with OK.'}]


def test_common_local_server_discovery(monkeypatch):
    class Response:
        def raise_for_status(self): pass
        def json(self): return {'data': [{'id': 'local-model'}]}
    calls = []
    def get(url, **kwargs):
        calls.append((url, kwargs))
        if '11434' in url:
            return Response()
        raise llm.httpx.ConnectError('not listening')
    monkeypatch.setattr(llm.httpx, 'get', get)
    assert llm.discover() == [{'name': 'Ollama', 'base_url': 'http://127.0.0.1:11434/v1', 'models': ['local-model']}]
    assert len(calls) == len(llm.LOCAL_SERVERS)
    assert all(call[1]['timeout'] <= 1 for call in calls)


def test_summary_mode_is_saved_without_credentials(tmp_path, monkeypatch):
    monkeypatch.setattr(llm, 'SETTINGS_FILE', tmp_path / 'llm.json')
    monkeypatch.setattr(llm, '_active', None)
    settings = llm.candidate('http://localhost:1234/v1', 'model', mode='summary')
    llm.save(settings)
    assert llm.public()['mode'] == 'summary'
    assert json.loads(llm.SETTINGS_FILE.read_text())['mode'] == 'summary'


def test_persistence_never_writes_key(tmp_path_factory, monkeypatch):
    path = tmp_path_factory.mktemp('llm') / 'llm.json'
    monkeypatch.setattr(llm, 'SETTINGS_FILE', path)
    monkeypatch.setattr(llm, '_active', None)
    llm.save(llm.Settings('http://localhost:1234/v1', 'model', 'secret', enabled=True))
    assert 'secret' not in path.read_text()
    llm.disable()
    assert json.loads(path.read_text())['enabled'] is False
