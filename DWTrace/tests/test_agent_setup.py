from fastapi.testclient import TestClient
from app import agent_setup
from app.main import app


def test_salt_is_created_once_and_reused(tmp_path, monkeypatch):
    monkeypatch.delenv('DWTRACE_EVENTS_SALT', raising=False)
    monkeypatch.setattr(agent_setup, 'SALT_FILE', tmp_path / 'trace.salt')
    first = agent_setup.salt()
    assert len(first) == 32 and (tmp_path / 'trace.salt').read_text(encoding='utf-8') == first
    assert agent_setup.salt() == first


def test_environment_salt_and_directory_win(tmp_path, monkeypatch):
    monkeypatch.setenv('DWTRACE_EVENTS_SALT', 'from-env')
    monkeypatch.setenv('DWTRACE_EVENTS_DIR', str(tmp_path / 'ev'))
    assert agent_setup.salt() == 'from-env'
    assert agent_setup.events_dir() == tmp_path / 'ev'


def test_setup_describes_how_to_attach_the_agent(tmp_path, monkeypatch):
    monkeypatch.setenv('DWTRACE_EVENTS_SALT', 'pepper')
    monkeypatch.setenv('DWTRACE_EVENTS_DIR', str(tmp_path / 'ev'))
    jar = tmp_path / 'dwtrace-agent.jar'
    jar.write_bytes(b'jar')
    monkeypatch.setattr(agent_setup, 'AGENT_JAR', jar)
    info = agent_setup.setup()
    assert info['agent_jar_present'] and info['build'] is None
    translator = info['jvm_options']['translator']
    assert translator.startswith('-javaagent:') and 'tags=true;ingestion=false' in translator and 'salt=pepper' in translator
    assert '\\' not in translator
    assert 'tags=false;ingestion=true' in info['jvm_options']['listener']
    assert agent_setup.agent_argument('all', tmp_path, 'x') == f"tags=true;ingestion=true;dir={str(tmp_path).replace(chr(92), '/')};salt=x"


def test_setup_reports_a_missing_jar(tmp_path, monkeypatch):
    monkeypatch.setattr(agent_setup, 'AGENT_JAR', tmp_path / 'missing.jar')
    info = agent_setup.setup()
    assert not info['agent_jar_present'] and 'build' in info['build'].lower()


def test_endpoints_expose_setup_and_coverage(tmp_path, monkeypatch):
    monkeypatch.setenv('DWTRACE_EVENTS_DIR', str(tmp_path))
    monkeypatch.setenv('DWTRACE_EVENTS_SALT', 'pepper')
    with TestClient(app) as client:
        assert 'jvm_options' in client.get('/api/agent/setup').json()
        coverage = client.get('/api/events/coverage').json()
        assert coverage['configured'] is True and coverage['status'] == 'No events found'
