from contextlib import asynccontextmanager
from typing import Literal
import os
import re
from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware
from pydantic import BaseModel, Field, SecretStr
from fastapi.exceptions import RequestValidationError
from app.config import BASE, DICTIONARIES_ROOT, SOURCE_ROOT
from app.algorithm_catalog import AlgorithmCatalog
from app.sql_catalog import Catalog
from app.source_evidence import SourceEvidence
from app.graph import translator_graph
from app import database, assistant, llm_settings
from app.dicom_inspector import inspect_dicom, parse_profiles
from app.lineage import Lineage
from app import model_agent, mcp_server, query_tools
from app import customer, trace, selection, ingestion
from app.log_index import LogIndex
from app.runtime_events import RuntimeEvents
from app import agent_setup, investigate_routes
import threading
from app import investigation, intelligence, algorithm_documents


@asynccontextmanager
async def lifespan(app):
    app.state.catalog = Catalog(DICTIONARIES_ROOT)
    app.state.evidence = SourceEvidence()
    app.state.algorithms = AlgorithmCatalog(SOURCE_ROOT, app.state.catalog, app.state.evidence)
    app.state.lineage = Lineage(app.state.catalog, app.state.evidence, app.state.algorithms)
    app.state.events = RuntimeEvents(agent_setup.events_dir(), agent_setup.salt())
    app.state.logs = LogIndex([SOURCE_ROOT, SOURCE_ROOT.parent / 'dicom-listener'])
    if os.getenv('DWTRACE_WARM_LOGS', '1') == '1':  # build the log index in the background so the first trace is not slow
        threading.Thread(target=app.state.logs.build, name='dwtrace-log-index', daemon=True).start()
    yield


app = FastAPI(title='DoseTrace', version='0.1.0', lifespan=lifespan,
              description='Source-backed DoseWatch data lineage and read-only study inspection.')
app.add_middleware(TrustedHostMiddleware, allowed_hosts=['127.0.0.1', 'localhost', 'testserver'])
app.mount('/static', StaticFiles(directory=BASE / 'static'), name='static')
app.include_router(mcp_server.router)
app.include_router(investigation.router)
app.include_router(investigate_routes.router)
app.include_router(intelligence.router)
app.include_router(algorithm_documents.router)


@app.middleware('http')
async def no_store(request, call_next):
    origin = request.headers.get('origin')
    if origin and origin != str(request.base_url).rstrip('/'):
        return JSONResponse(status_code=403, content={'detail': 'Cross-origin requests are not allowed.'})
    response = await call_next(request)
    response.headers['Cache-Control'] = 'no-store'
    response.headers['X-Content-Type-Options'] = 'nosniff'
    response.headers['Referrer-Policy'] = 'no-referrer'
    return response


@app.exception_handler(database.DatabaseUnavailable)
async def database_error(request, exc):
    return JSONResponse(status_code=503, content={'detail': str(exc)})


@app.exception_handler(RequestValidationError)
async def invalid_request(request, exc):
    # Never echo submitted credentials through validation errors.
    return JSONResponse(status_code=422, content={'detail': 'Invalid request fields.',
                        'errors': [{'field': '.'.join(str(v) for v in e['loc']), 'message': e['msg']} for e in exc.errors()]})


@app.get('/')
def index():
    return FileResponse(BASE / 'static/index.html')


@app.get('/api/health')
def health():
    c = app.state.catalog
    return {'status': 'ready', 'translators': len(c.translators), 'mapping_rules': len(c.elements),
            'dictionary_paths': len(c.dictionary), 'source_evidence': len(app.state.evidence.records),
            'warnings': c.warnings, 'assistant': assistant.status()}


@app.get('/api/database/status')
def db_status():
    with database.connection() as db:
        database.rows(db, 'SELECT 1 AS connected')
    return {'connected': True, 'mode': 'read-only'}


class DatabaseRequest(BaseModel):
    host: str = Field(min_length=1, max_length=255, pattern=r'^[A-Za-z0-9._:-]+$')
    port: int = Field(default=3306, ge=1, le=65535)
    user: str = Field(min_length=1, max_length=128)
    password: SecretStr | None = None
    database: str = Field(default='serphydose', min_length=1, max_length=128)
    remember_password: bool = False


@app.get('/api/database/config')
def database_config():
    return database.public_settings()


def check_connection(request, apply):
    return database.configure(request.host, request.port, request.user,
                              request.password.get_secret_value() if request.password is not None else None,
                              request.database, apply)


@app.post('/api/database/test')
def test_connection(request: DatabaseRequest):
    return check_connection(request, False)


@app.post('/api/database/connect')
def connect_database(request: DatabaseRequest):
    result = check_connection(request, True)
    password = request.password.get_secret_value() if request.password is not None else database.current_settings().password
    database.remember_connection(request.host, request.port, request.user, password, request.database, request.remember_password)
    return result


@app.get('/api/database/connections')
def saved_connections():
    return database.list_connections()


@app.delete('/api/database/connections/{name}')
def delete_saved_connection(name: str):
    database.delete_connection(name)
    return database.list_connections()


class UseConnectionRequest(BaseModel):
    password: SecretStr | None = None


class MultiDatabaseRequest(BaseModel):
    connections: list[str] = Field(min_length=1, max_length=10)


@app.post('/api/database/multi-overview')
def multi_database_overview(request: MultiDatabaseRequest):
    try:
        return {'databases': database.multi_database_overview(request.connections)}
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None


@app.post('/api/database/connections/{name}/use')
def use_saved_connection(name: str, request: UseConnectionRequest):
    saved = database.get_connection(name)
    if not saved:
        raise HTTPException(404, 'Saved connection not found.')
    password = request.password.get_secret_value() if request.password is not None else saved.get('password')
    if not password:
        raise HTTPException(422, 'This saved connection did not remember a password. Enter it to connect.')
    result = database.configure(saved['host'], saved['port'], saved['user'], password, saved['database'], True)
    database.remember_connection(saved['host'], saved['port'], saved['user'], password, saved['database'], bool(saved.get('password')))
    return result


@app.get('/api/translators')
def translators(q: str = Query('', max_length=200), modality: str = Query('', max_length=5)):
    return app.state.catalog.listing(q, modality)


def require_translator(key):
    if key not in app.state.catalog.translators:
        raise HTTPException(404, 'Translator not found in the local dictionary snapshot.')


@app.get('/api/translators/{key}')
def translator(key: int):
    require_translator(key)
    c = app.state.catalog
    mappings = [dict(m, target_mapping=app.state.evidence.targets.get(m['name'])) for m in c.mappings(key)]
    return {'translator': c.translators[key], 'chain': c.chain(key), 'mappings': mappings}


@app.get('/api/translators/{key}/graph')
def graph(key: int, field: str | None = Query(None, max_length=300)):
    require_translator(key)
    try:
        result = translator_graph(app.state.catalog, app.state.evidence, key, field)
        if field:
            mapping = next(m for m in app.state.catalog.mappings(key) if m['name'] == field)
            source = next(n['id'] for n in result['nodes'] if n['kind'] == 'field' and n['label'] == field)
            existing = {n['id'] for n in result['nodes']}
            usage = app.state.lineage.by_id.get(mapping['id'], {})
            for link in usage.get('computations', []):
                if link['id'] in existing:
                    continue
                existing.add(link['id'])
                matched_via = link.get('matched_via') or []
                description = link['confidence'] + (f" Matched via {'/'.join(matched_via)}." if matched_via else '')
                item = app.state.algorithms.items.get(link['id'])
                all_fields = sorted(f['name'] for f in item['field_reads']) if item else []
                all_tags = sorted(f"{t['keyword']} ({'/'.join(t['roles'])})" for t in item['direct_tags']) if item else []
                result['nodes'].append({'id': link['id'], 'label': link['label'], 'kind': 'algorithm', 'lane': 4,
                    'subtitle': '/'.join(matched_via) or None, 'description': description, 'evidence': link['evidence'],
                    'inputs': all_fields[:40] + ([f'+{len(all_fields)-40} more fields'] if len(all_fields) > 40 else []),
                    'derived_inputs': all_tags[:40] + ([f'+{len(all_tags)-40} more tags'] if len(all_tags) > 40 else [])})
                result['edges'].append({'source': source, 'target': link['id'], 'kind': 'source',
                    'label': '/'.join(matched_via) or link['confidence'], 'evidence': link['evidence']})
            if usage.get('computations'):
                result['nodes'] = [n for n in result['nodes'] if n['id'] != 'coverage']
                result['edges'] = [e for e in result['edges'] if e['target'] != 'coverage']
            if usage.get('storage'):
                result['nodes'].append({'id': 'storage', 'label': 'Declared database columns', 'kind': 'output', 'lane': 5,
                    'description': 'JPA source declarations; live storage for this study is unconfirmed.',
                    'outputs': [b['table']+'.'+b['column'] for b in usage['storage']],
                    'evidence': [b['evidence'] for b in usage['storage']]})
                result['edges'].append({'source': 'target' if 'target' in existing else source, 'target': 'storage',
                    'kind': 'source', 'label': 'declared persistence mapping'})
        return result
    except KeyError:
        raise HTTPException(404, 'Field not found in this translator.') from None


@app.get('/api/translators/{key}/drift')
def drift(key: int):
    require_translator(key)
    c = app.state.catalog
    return database.translator_drift(c.translators[key]['CODE'], c.mappings(key))


@app.get('/api/evidence/{key}')
def evidence(key: str):
    if key.startswith('element:') and key[8:].isdigit():
        item = app.state.catalog.evidence(int(key[8:]))
    else:
        item = app.state.evidence.records.get(key)
    if not item:
        raise HTTPException(404, 'Evidence unavailable in this source checkout.')
    return item


@app.get('/api/algorithms')
def algorithms():
    return app.state.evidence.algorithms()


@app.get('/api/algorithm-catalog')
def algorithm_catalog():
    return app.state.algorithms.listing()


@app.get('/api/algorithm-catalog/{key}')
def algorithm_detail(key: str, translator_id: int | None = None):
    if key not in app.state.algorithms.items:
        raise HTTPException(404, 'Algorithm family not found.')
    if translator_id is not None:
        require_translator(translator_id)
    return app.state.algorithms.detail(key, translator_id)


@app.get('/api/studies')
def study_search(q: str = Query('', max_length=255), kind: Literal['auto', 'id', 'study_id', 'uid'] = 'auto'):
    return database.studies(q.strip(), kind)


@app.get('/api/studies/suggestions')
def suggestions(q: str = Query('', max_length=255), kind: Literal['auto', 'id', 'study_id', 'uid'] = 'auto'):
    return database.study_suggestions(q.strip(), kind)


@app.get('/api/studies/{study_id}')
def study(study_id: int):
    snapshot = database.study_snapshot(study_id)
    if snapshot is None:
        raise HTTPException(404, 'Study not found.')
    return snapshot


@app.get('/api/studies/{study_id}/trace')
def study_trace(study_id: int, reveal: bool = False):
    snapshot = database.study_snapshot(study_id)
    if snapshot is None:
        raise HTTPException(404, 'Study not found.')
    return trace.study_trace(snapshot, database.message_bytes, app.state.catalog, app.state.lineage, reveal, logs=app.state.logs, events=app.state.events)


@app.get('/api/translator-selection')
def translator_selection(model: str = Query('', max_length=200), modality: str = Query('', max_length=8),
                         message_type: str = Query('', max_length=30), manufacturer: str = Query('', max_length=200),
                         recorded: str = Query('', max_length=128)):
    result = selection.resolve(app.state.catalog, model, modality or None, message_type or None, manufacturer or None, recorded or None)
    found = app.state.catalog.find(recorded) if recorded else None
    result['directives'] = selection.directives(app.state.catalog, found['ID'] if found else None)
    return result


@app.get('/api/ingestion/summary')
def ingestion_summary():
    return ingestion.summarize(database.message_state_counts())


@app.get('/api/agent/setup')
def agent_setup_info():
    return agent_setup.setup()


@app.get('/api/events/coverage')
def events_coverage():
    return app.state.events.coverage()


@app.get('/api/logs')
def log_search(q: str = Query('', max_length=200), level: Literal['', 'trace', 'debug', 'info', 'warn', 'error'] = '',
               offset: int = Query(0, ge=0, le=100000), limit: int = Query(50, ge=1, le=200)):
    return app.state.logs.search(q, level, limit, offset)


@app.get('/api/customer/answers')
def customer_answers(translator_id: int | None = None, study_id: int | None = Query(None, gt=0)):
    if translator_id is not None:
        require_translator(translator_id)
    try:
        return customer.overview(app.state, translator_id, study_id)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None


@app.get('/api/messages/{message_id}/tags')
def tags(message_id: int, reveal: bool = False, translator_id: int | None = None):
    try:
        payload = database.message_bytes(message_id)
        result = inspect_dicom(payload, reveal)
    except database.DatabaseUnavailable:
        raise
    except Exception as exc:
        message = str(exc) if isinstance(exc, ValueError) else 'The stored container could not be parsed as DICOM.'
        raise HTTPException(422, message) from None
    if translator_id is not None and translator_id in app.state.catalog.translators:
        by_path = {}
        for m in app.state.catalog.mappings(translator_id):
            if m['path']:
                by_path.setdefault(m['path'].upper(), m)

        def computations_for(row_id):
            links = app.state.lineage.by_id.get(row_id, {}).get('computations', [])
            return [{'id': link['id'], 'label': link['label'], 'confidence': link['confidence'],
                    'matched_via': link.get('matched_via') or []} for link in links]
        for entry in result['tags']:
            cleaned = re.sub(r'\[\d+\]', '', entry['path']).upper()
            mapping = by_path.get(cleaned)
            entry['mapped_field'] = mapping['name'] if mapping else None
            entry['computations'] = computations_for(mapping['id']) if mapping else computations_for('direct:' + cleaned)
            entry['stored_but_unmapped'] = mapping is None and not entry['computations']
    return result


@app.get('/api/anonymization')
def anonymization():
    return parse_profiles(*database.deid_profiles())


class AssistantRequest(BaseModel):
    question: str = Field(min_length=3, max_length=2000)
    translator_id: int | None = None
    use_llm: bool = False
    profile: Literal['customer', 'developer'] = 'customer'
    include_database: bool = False
    study_id: int | None = Field(default=None, gt=0)
    reveal_identifiers: bool = False


class LlmRequest(BaseModel):
    base_url: str = Field(min_length=1, max_length=2000)
    model: str = Field(default='', max_length=250)
    api_key: SecretStr | None = None
    timeout: int = Field(default=90, ge=5, le=180)
    remember: bool = True
    mode: Literal['tools', 'summary'] = 'tools'


@app.get('/api/llm/config')
def llm_config():
    return dict(llm_settings.public(), status=assistant.status())


@app.post('/api/llm/disable')
def llm_disable():
    llm_settings.disable()
    return llm_config()


@app.get('/api/llm/discover')
def llm_discover():
    return {'servers': llm_settings.discover()}


@app.post('/api/llm/{action}')
def llm_action(action: Literal['models', 'test', 'save'], request: LlmRequest):
    try:
        settings = llm_settings.candidate(request.base_url, request.model,
                                         request.api_key.get_secret_value() if request.api_key is not None else None,
                                         request.timeout, request.mode)
        if action == 'models':
            return {'models': llm_settings.models(settings)}
        result = llm_settings.test(settings)
        if action == 'save':
            llm_settings.save(settings, request.remember)
            return llm_config()
        return result
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None


@app.post('/api/assistant')
def ask(request: AssistantRequest):
    try:
        if request.use_llm:
            with database.pinned_settings():
                return model_agent.answer(app.state, request.question, request.profile, request.include_database,
                                          request.study_id, request.translator_id, request.reveal_identifiers)
        return assistant.answer(request.question, app.state.catalog, app.state.evidence, request.translator_id, request.use_llm, request.profile)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None


@app.get('/api/reports/dose-leaderboard')
def report_dose_leaderboard(limit: int = Query(10, ge=1, le=50), reveal: bool = False):
    return {'rows': database.dose_leaderboard(limit, reveal), 'reveal_identifiers': reveal}


@app.get('/api/reports/modality-ranking')
def report_modality_ranking(limit: int = Query(10, ge=1, le=50)):
    return {'rows': database.modality_ranking(limit)}


@app.get('/api/reports/high-dose-studies')
def report_high_dose_studies(min_dose: float | None = Query(None, ge=0), limit: int = Query(20, ge=1, le=50), reveal: bool = False):
    return {'rows': database.high_dose_studies(min_dose, limit, reveal), 'reveal_identifiers': reveal}


@app.get('/api/tag-usage')
def tag_usage(q: str = Query('', max_length=255), translator_id: int | None = None,
              offset: int = Query(0, ge=0, le=100000)):
    if translator_id is not None:
        require_translator(translator_id)
    return app.state.lineage.search(q, translator_id, offset)


@app.get('/api/tag-ranking')
def tag_ranking():
    return {'rows': app.state.lineage.ranking(),
            'basis': 'Ascending number of dictionary rule definitions per tag or SR path, not production execution frequency.'}


@app.get('/api/tools')
def tools():
    return {'description': 'Read-only tool contracts for LLM integrations. Invoke using the documented REST endpoints. No arbitrary SQL tool is exposed.',
            'mcp_endpoint': '/mcp', 'mcp_tools': query_tools.definitions(),
            'tools': [
                {'name': 'list_translators', 'method': 'GET', 'endpoint': '/api/translators?q={query}'},
                {'name': 'get_translator_rules', 'method': 'GET', 'endpoint': '/api/translators/{id}'},
                {'name': 'get_field_lineage', 'method': 'GET', 'endpoint': '/api/translators/{id}/graph?field={field}'},
                {'name': 'get_source_evidence', 'method': 'GET', 'endpoint': '/api/evidence/{id}'},
                {'name': 'list_algorithms', 'method': 'GET', 'endpoint': '/api/algorithms'}]}
