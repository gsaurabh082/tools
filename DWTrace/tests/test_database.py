import pytest
import pymysql
from app import database


def test_remember_connection_strips_password_from_listing(monkeypatch, tmp_path):
    monkeypatch.setattr(database, 'CONNECTIONS_FILE', tmp_path / 'db_connections.json')
    database.remember_connection('10.1.2.3', 3306, 'root', 'secret', 'serphydose', remember_password=True)
    entries = database.list_connections()
    assert len(entries) == 1
    assert entries[0]['password_configured'] is True
    assert 'password' not in entries[0]


def test_remember_connection_without_remember_flag_keeps_no_password(monkeypatch, tmp_path):
    monkeypatch.setattr(database, 'CONNECTIONS_FILE', tmp_path / 'db_connections.json')
    database.remember_connection('10.1.2.3', 3306, 'root', 'secret', 'serphydose', remember_password=False)
    entries = database.list_connections()
    assert entries[0]['password_configured'] is False
    assert database.get_connection(entries[0]['name']).get('password') is None


def test_remember_connection_upserts_same_identity(monkeypatch, tmp_path):
    monkeypatch.setattr(database, 'CONNECTIONS_FILE', tmp_path / 'db_connections.json')
    database.remember_connection('10.1.2.3', 3306, 'root', 'secret', 'serphydose', remember_password=True)
    database.remember_connection('10.1.2.3', 3306, 'root', 'secret2', 'serphydose', remember_password=True)
    entries = database.list_connections()
    assert len(entries) == 1
    assert database.get_connection(entries[0]['name'])['password'] == 'secret2'


def test_remember_connection_caps_history(monkeypatch, tmp_path):
    monkeypatch.setattr(database, 'CONNECTIONS_FILE', tmp_path / 'db_connections.json')
    for i in range(database.MAX_CONNECTIONS + 3):
        database.remember_connection(f'10.1.2.{i}', 3306, 'root', 'secret', 'serphydose', remember_password=False)
    assert len(database.list_connections()) == database.MAX_CONNECTIONS


def test_delete_connection_removes_entry(monkeypatch, tmp_path):
    monkeypatch.setattr(database, 'CONNECTIONS_FILE', tmp_path / 'db_connections.json')
    database.remember_connection('10.1.2.3', 3306, 'root', 'secret', 'serphydose', remember_password=True)
    name = database.list_connections()[0]['name']
    database.delete_connection(name)
    assert database.list_connections() == []


def test_suggestions_escape_wildcards_and_bind_inputs(monkeypatch):
    from contextlib import contextmanager
    captured = []

    @contextmanager
    def connected():
        yield object()

    monkeypatch.setattr(database, 'connection', connected)
    monkeypatch.setattr(database, 'rows', lambda db, sql, params: captured.append((sql, params)) or [])
    database.study_suggestions('1.2%_!', 'uid')
    assert captured[-1][1] == ('1.2!%!_!!%',)
    assert 'LIMIT 20' in captured[-1][0]
    assert '1.2' not in captured[-1][0]
    database.studies('105', 'auto')
    assert captured[-1][1] == ('105', '105', '105')
    assert 'STUDY_ID=%s' in captured[-1][0] and 'ID=%s' in captured[-1][0]


def test_transient_connection_retry_is_bounded(monkeypatch):
    attempts = []
    sentinel = object()

    def connect(**kwargs):
        attempts.append(kwargs)
        if len(attempts) == 1:
            raise pymysql.OperationalError(2003, 'test timeout')
        return sentinel

    monkeypatch.setenv('DWTRACE_DB_HOST', 'test.invalid')
    monkeypatch.setattr(database.pymysql, 'connect', connect)
    assert database.open_connection() is sentinel
    assert len(attempts) == 2


def test_readonly_and_cleanup_are_enforced(monkeypatch):
    commands = []

    class Cursor:
        def __enter__(self): return self
        def __exit__(self, *args): pass
        def execute(self, statement): commands.append(statement)

    class Connection:
        def cursor(self): return Cursor()
        def rollback(self): commands.append('rollback')
        def close(self): commands.append('close')

    monkeypatch.setenv('DWTRACE_DB_HOST', 'test.invalid')
    monkeypatch.setattr(database, 'open_connection', lambda: Connection())
    with pytest.raises(RuntimeError):
        with database.connection():
            raise RuntimeError('processing failed')
    assert commands == ['SET SESSION TRANSACTION READ ONLY', 'rollback', 'close']


def test_failed_connection_change_preserves_active_settings(monkeypatch):
    from contextlib import contextmanager
    original = database.Settings('original.invalid', 3306, 'reader', 'secret-one')
    monkeypatch.setattr(database, '_settings', original)

    @contextmanager
    def failing(settings):
        raise database.DatabaseUnavailable('Cannot connect')
        yield

    monkeypatch.setattr(database, 'connection', failing)
    with pytest.raises(database.DatabaseUnavailable):
        database.configure('new.invalid', 3306, 'reader', 'secret-two', 'serphydose', True)
    assert database.current_settings() == original
    assert 'secret-one' not in repr(original)
    assert 'password' not in database.public_settings()


def test_test_only_and_successful_switch(monkeypatch):
    from contextlib import contextmanager
    original = database.Settings('original.invalid', 3306, 'reader', 'secret-one')
    monkeypatch.setattr(database, '_settings', original)
    candidates = []

    @contextmanager
    def connected(settings):
        candidates.append(settings)
        yield object()

    monkeypatch.setattr(database, 'connection', connected)
    monkeypatch.setattr(database, 'rows', lambda *args: [{'TABLE_NAME': t} for t in ('study','serie','dicom_message')])
    database.configure('new.invalid', 3306, 'reader', None, 'serphydose', False)
    assert database.current_settings() == original
    assert candidates[-1].password == ''  # Never reuse an old host's secret on a new host.
    database.configure('original.invalid', 3306, 'reader', None, 'other_schema', True)
    assert database.current_settings().database == 'other_schema'
    assert database.current_settings().password == 'secret-one'


def test_multi_database_overview_uses_saved_readonly_credentials(monkeypatch, tmp_path):
    from contextlib import contextmanager
    monkeypatch.setattr(database, 'CONNECTIONS_FILE', tmp_path / 'db_connections.json')
    database.remember_connection('10.0.0.1', 3306, 'reader', 'secret', 'dose_a', True)
    connections = []

    @contextmanager
    def connected(settings):
        connections.append(settings)
        yield object()

    def fake_rows(db, sql, params=()):
        if 'GROUP BY MODALITY' not in sql:
            return [{'STUDY_COUNT': 12}]
        return [{'MODALITY': 'CT', 'STUDY_COUNT': 10, 'TOTAL_DOSE_MSV': 25.0}]

    monkeypatch.setattr(database, 'connection', connected)
    monkeypatch.setattr(database, 'rows', fake_rows)
    result = database.multi_database_overview([database.list_connections()[0]['name']])

    assert result[0]['study_count'] == 12
    assert result[0]['modalities'][0]['MODALITY'] == 'CT'
    assert connections[0].database == 'dose_a'
    assert 'secret' not in repr(result)


def test_multi_database_overview_explains_missing_saved_password(monkeypatch, tmp_path):
    monkeypatch.setattr(database, 'CONNECTIONS_FILE', tmp_path / 'db_connections.json')
    database.remember_connection('10.0.0.2', 3306, 'reader', 'secret', 'dose_b', False)
    name = database.list_connections()[0]['name']

    result = database.multi_database_overview([name])

    assert 'Password was not saved' in result[0]['error']


def test_multi_database_overview_rejects_duplicate_connections():
    with pytest.raises(ValueError):
        database.multi_database_overview(['same', 'same'])
