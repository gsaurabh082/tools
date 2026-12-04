"""HTTP surface for guided investigation. `ref` is a database study id or the word `demo` (synthetic study, no database)."""
import json
import threading
import time
from typing import Literal
from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import Response
from app import database, demo, diagnostics, investigate, trace

router = APIRouter(prefix='/api/investigate', tags=['investigate'])
TTL_SECONDS, MAX_CACHED = 60, 8
_cache, _lock = {}, threading.Lock()


def without_values(result):
    """The investigation views and exports never need attribute values, so they are removed before the result leaves the server."""
    for tag in result.get('tags', []):
        tag.pop('sample', None)
    return result


def get_trace(request, ref):
    state = request.app.state
    if ref == 'demo':
        try:
            return without_values(demo.demo_trace(state.catalog, state.lineage, state.logs))
        except ValueError as exc:
            raise HTTPException(503, str(exc)) from None
    if not ref.isdecimal() or int(ref) <= 0:
        raise HTTPException(422, 'Use a database study id or "demo".')
    settings = database.current_settings()
    key = (settings.host, settings.port, settings.database, settings.user, int(ref))
    now = time.monotonic()
    with _lock:
        hit = _cache.get(key)
        if hit and now - hit[0] < TTL_SECONDS:
            return hit[1]
    snapshot = database.study_snapshot(int(ref))
    if snapshot is None:
        raise HTTPException(404, 'Study not found.')
    payloads = database.message_payloads([m['ID'] for m in snapshot['messages'][:trace.MAX_MESSAGES]])

    def fetch(message_id):
        payload = payloads[message_id]
        if isinstance(payload, Exception):
            raise payload
        return payload
    result = trace.study_trace(snapshot, fetch, state.catalog, state.lineage, False, logs=state.logs, events=state.events)
    result['findings'] = investigate.findings(result)
    without_values(result)
    with _lock:
        _cache[key] = (now, result)
        while len(_cache) > MAX_CACHED:
            _cache.pop(next(iter(_cache)))
    return result


@router.get('/diagnostics')
def setup_check(request: Request, database_probe: bool = Query(True, alias='database')):
    return diagnostics.run(request.app.state, database_probe)


@router.get('/impact')
def tag_impact(request: Request, q: str = Query(..., min_length=2, max_length=200)):
    state = request.app.state
    return investigate.impact(state.catalog, state.lineage, state.logs if getattr(state.logs, '_built', False) else None, state.events, q.strip())


@router.get('/compare')
def compare_studies(request: Request, a: str = Query(..., max_length=20), b: str = Query(..., max_length=20)):
    if a == b:
        raise HTTPException(422, 'Choose two different studies.')
    return investigate.compare(get_trace(request, a), get_trace(request, b), f'Study {a}', f'Study {b}')


@router.get('/{ref}/trace')
def study_trace(request: Request, ref: str):
    return get_trace(request, ref)


@router.get('/{ref}/why')
def why_missing(request: Request, ref: str, q: str = Query(..., min_length=2, max_length=200)):
    return investigate.why(get_trace(request, ref), q.strip())


@router.get('/{ref}/export')
def export(request: Request, ref: str, format: Literal['csv', 'md', 'html', 'json'] = 'html',
           audience: Literal['technical', 'customer'] = 'technical'):
    result = get_trace(request, ref)
    name = f"dwtrace-study-{ref}-{audience}"
    if format == 'csv':
        body, mime = investigate.to_csv(result), 'text/csv; charset=utf-8'
    elif format == 'md':
        body, mime = investigate.to_markdown(result, audience), 'text/markdown; charset=utf-8'
    elif format == 'html':
        body, mime = investigate.to_html(result, audience), 'text/html; charset=utf-8'
    else:
        body, mime = json.dumps(result, indent=2, default=list), 'application/json'
    return Response(body, media_type=mime, headers={'Content-Disposition': f'attachment; filename="{name}.{format}"'})
