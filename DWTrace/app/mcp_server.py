"""Stateless JSON Streamable HTTP MCP, protocol 2025-11-25 compatibility."""
import json
import secrets
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, Response
from pydantic import ValidationError
from starlette.concurrency import run_in_threadpool
from app import query_tools, database

router = APIRouter()
TOKEN = secrets.token_urlsafe(32)


@router.get('/api/mcp/config')
def config():
    return {'endpoint': '/mcp', 'token': TOKEN, 'protocol': '2025-11-25',
            'tools': query_tools.definitions(), 'note': 'Bearer token changes on restart. Local access only; uses the current database connection.'}


@router.get('/mcp')
def no_stream():
    return Response(status_code=405, headers={'Allow': 'POST'})


@router.post('/mcp')
async def rpc(request: Request):
    if not secrets.compare_digest(request.headers.get('authorization', ''), 'Bearer '+TOKEN):
        return JSONResponse({'error': 'Bearer token required.'}, status_code=401)
    raw = await request.body()
    if len(raw) > 64000:
        return Response(status_code=413)
    try:
        body = json.loads(raw)
    except ValueError:
        return JSONResponse({'jsonrpc': '2.0', 'id': None, 'error': {'code': -32700, 'message': 'Invalid JSON'}})
    if not isinstance(body, dict) or body.get('jsonrpc') != '2.0' or not isinstance(body.get('method'), str):
        return JSONResponse({'jsonrpc': '2.0', 'id': None, 'error': {'code': -32600, 'message': 'Invalid request'}})
    if 'id' not in body:
        return Response(status_code=202)
    ident, method, params = body['id'], body['method'], body.get('params', {})
    def result(data):
        return JSONResponse({'jsonrpc': '2.0', 'id': ident, 'result': data})
    def error(code, message):
        return JSONResponse({'jsonrpc': '2.0', 'id': ident, 'error': {'code': code, 'message': message}})
    if not isinstance(params, dict):
        return error(-32602, 'Invalid params')
    if method == 'initialize':
        requested = params.get('protocolVersion')
        version = requested if requested in ('2025-11-25', '2025-06-18') else '2025-11-25'
        return result({'protocolVersion': version, 'capabilities': {'tools': {'listChanged': False}},
                       'serverInfo': {'name': 'dwtrace', 'version': '0.2.0'}})
    if method == 'ping':
        return result({})
    if method == 'tools/list':
        return result({'tools': query_tools.definitions()})
    if method == 'tools/call':
        try:
            name, arguments = params.get('name'), params.get('arguments', {})
            if not isinstance(name, str) or not isinstance(arguments, dict):
                return error(-32602, 'Invalid tool arguments')
            data = await run_in_threadpool(query_tools.call, request.app.state, name, arguments)
            return result({'content': [{'type': 'text', 'text': query_tools.bounded(data)}], 'isError': False})
        except (ValueError, ValidationError, database.DatabaseUnavailable):
            return result({'content': [{'type': 'text', 'text': 'Tool failed. Check arguments, schema and database connection.'}], 'isError': True})
    return error(-32601, 'Method not found')
