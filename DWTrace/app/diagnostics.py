"""Setup check: is DWTrace ready, and what is missing? Every check says what to do when it is not ok."""
from app import agent_setup, database
from app.config import DICTIONARIES_ROOT, SOURCE_ROOT


def _check(id_, title, status, detail, fix=None):
    return {'id': id_, 'title': title, 'status': status, 'detail': detail, 'fix': fix}


def run(state, probe_database=True):
    checks = []
    catalog = state.catalog
    checks.append(_check('dictionary', 'Translator dictionary', 'ok' if catalog.translators else 'fail',
                         f'{len(catalog.translators)} translators, {len(catalog.elements)} rules, {len(catalog.dictionary)} paths' if catalog.translators
                         else f'Not found under {DICTIONARIES_ROOT}',
                         None if catalog.translators else 'Set DWTRACE_DICTIONARIES_ROOT to the Dictionaries checkout and restart.'))
    configs = len(catalog.selection.get('translator_configuration', []))
    checks.append(_check('selection', 'Translator selection tables', 'ok' if configs else 'warn',
                         f'{configs} device configurations loaded' if configs else 'translator_configuration.sql was not loaded',
                         None if configs else 'Translator selection evidence will be empty; check the Dictionaries checkout.'))
    records, families = len(state.evidence.records), len(state.algorithms.items)
    checks.append(_check('source', 'DoseWatch source index', 'ok' if records else 'warn',
                         f'{records} evidence records, {families} calculation families' if records else f'No source indexed under {SOURCE_ROOT}',
                         None if records else 'Set DWTRACE_SOURCE_ROOT to the dosewatch-all checkout and restart.'))
    logs = state.logs
    built = getattr(logs, '_built', False)
    checks.append(_check('logs', 'Log statement index', 'ok' if built else 'warn',
                         f'{len(logs.entries)} statements in {logs.files} files' if built else 'Not built yet; it builds in the background after start.',
                         None if built else 'Wait a few seconds and refresh.'))
    if probe_database:
        settings = database.current_settings()
        if not settings.host:
            checks.append(_check('database', 'DoseWatch database', 'warn', 'No database is configured.',
                                 'Use the Database connection control in the header, or try the demo study without a database.'))
        else:
            try:
                with database.connection() as db:
                    database.rows(db, 'SELECT 1 AS connected')
                checks.append(_check('database', 'DoseWatch database', 'ok', f'Connected read-only to {settings.database}.'))
            except database.DatabaseUnavailable as exc:
                checks.append(_check('database', 'DoseWatch database', 'fail', str(exc), 'Check host, port, user and password in Database connection.'))
    jar = agent_setup.AGENT_JAR
    checks.append(_check('agent_jar', 'Runtime tracing agent', 'ok' if jar.is_file() else 'warn',
                         f'{jar.name} ({jar.stat().st_size // 1024} KB)' if jar.is_file() else 'The agent jar is not built.',
                         None if jar.is_file() else 'Run agent/build.ps1 (or agent/build.sh).'))
    coverage = state.events.coverage()
    events = coverage.get('events', 0) + coverage.get('ingestion_events', 0)
    if not coverage.get('directory_exists', False):
        checks.append(_check('events', 'Runtime events', 'warn', f"Events directory {agent_setup.events_dir()} does not exist yet.",
                             'Attach the agent with the options from Setup; the agent creates the directory.'))
    elif events == 0:
        checks.append(_check('events', 'Runtime events', 'warn', 'The events directory exists but holds no events.',
                             'Attach the agent to the translator and listener JVMs, restart them and process a study.'))
    else:
        checks.append(_check('events', 'Runtime events', 'ok', f"{coverage.get('events', 0)} tag events and {coverage.get('ingestion_events', 0)} ingestion events "
                             f"for {coverage.get('studies', 0)} studies ({coverage.get('first_event')} to {coverage.get('last_event')})."))
    checks.append(_check('salt', 'Identifier hashing salt', 'ok', f"From {agent_setup.setup()['salt_source']}. Agents and DWTrace must use the same value."))
    statuses = {c['status'] for c in checks}
    return {'status': 'fail' if 'fail' in statuses else 'warn' if 'warn' in statuses else 'ok', 'checks': checks,
            'agent_setup': agent_setup.setup(), 'demo_available': True}
