"""Configuration for a local or other OpenAI-compatible inference server."""
from dataclasses import dataclass, field, replace
import json
import os
from threading import RLock
from urllib.parse import urlsplit
import httpx
from app.config import BASE

SETTINGS_FILE = BASE / 'data/llm.json'
_active = None
_lock = RLock()


@dataclass(frozen=True)
class Settings:
    base_url: str = ''
    model: str = ''
    api_key: str = field(default='', repr=False)
    timeout: int = 90
    enabled: bool = False
    mode: str = 'tools'


LOCAL_SERVERS = (
    ('LM Studio', 'http://127.0.0.1:1234/v1'),
    ('Ollama', 'http://127.0.0.1:11434/v1'),
    ('Jan', 'http://127.0.0.1:1337/v1'),
    ('vLLM', 'http://127.0.0.1:8000/v1'),
    ('LocalAI', 'http://127.0.0.1:8080/v1'),
)


def current():
    with _lock:
        if _active is not None:
            return _active
        base = os.getenv('DWTRACE_LLM_BASE_URL', '').rstrip('/')
        settings = Settings(base, os.getenv('DWTRACE_LLM_MODEL', ''), os.getenv('DWTRACE_LLM_API_KEY', ''),
                            enabled=bool(base and os.getenv('DWTRACE_LLM_MODEL')))
        if SETTINGS_FILE.exists():
            try:
                data = json.loads(SETTINGS_FILE.read_text(encoding='utf-8'))
                settings = Settings(data['base_url'], data['model'], settings.api_key if data['base_url'] == base else '',
                                    data['timeout'], data['enabled'], data.get('mode', 'tools'))
            except (OSError, ValueError, KeyError, TypeError):
                pass
        return settings


def public():
    settings = current()
    return {'base_url': settings.base_url, 'model': settings.model, 'timeout': settings.timeout,
            'enabled': settings.enabled, 'api_key_configured': bool(settings.api_key), 'mode': settings.mode}


def candidate(base_url, model='', api_key=None, timeout=90, mode='tools'):
    base_url = base_url.strip().rstrip('/')
    parts = urlsplit(base_url)
    if parts.scheme not in ('http', 'https') or not parts.hostname or parts.username or parts.password or parts.query or parts.fragment:
        raise ValueError('Enter an HTTP(S) API base URL without credentials, query parameters or fragments.')
    try:
        parts.port
    except ValueError:
        raise ValueError('The endpoint port is invalid.') from None
    previous = current()
    if api_key is None:
        api_key = previous.api_key if previous.base_url == base_url else ''
    if mode not in ('tools', 'summary'):
        raise ValueError('Choose tool calling or evidence summary mode.')
    return Settings(base_url, model.strip(), api_key, timeout, True, mode)


def headers(settings):
    return {'Authorization': 'Bearer ' + settings.api_key} if settings.api_key else {}


def models(settings):
    try:
        response = httpx.get(settings.base_url + '/models', headers=headers(settings), timeout=10, follow_redirects=False)
        response.raise_for_status()
        data = response.json()['data']
        if not isinstance(data, list):
            raise ValueError()
        return sorted({m['id'] for m in data if isinstance(m, dict) and isinstance(m.get('id'), str)})[:200]
    except (httpx.HTTPError, ValueError, KeyError, TypeError):
        raise ValueError('Model discovery failed. Check the running server, API base URL and API key. You can also enter a model name manually.') from None


def discover():
    found = []
    for name, base_url in LOCAL_SERVERS:
        try:
            response = httpx.get(base_url + '/models', timeout=0.8, follow_redirects=False)
            response.raise_for_status()
            data = response.json()['data']
            if isinstance(data, list):
                model_ids = sorted({item['id'] for item in data
                                    if isinstance(item, dict) and isinstance(item.get('id'), str)})[:200]
                if model_ids:
                    found.append({'name': name, 'base_url': base_url, 'models': model_ids})
        except (httpx.HTTPError, ValueError, KeyError, TypeError):
            continue
    return found


def test(settings):
    if not settings.model:
        raise ValueError('Select or enter a model first.')
    try:
        response = httpx.post(settings.base_url + '/chat/completions', headers=headers(settings), timeout=settings.timeout,
                              follow_redirects=False, json={'model': settings.model, 'max_tokens': 16,
                              'messages': [{'role': 'user', 'content': 'Reply with OK.'}]})
        response.raise_for_status()
        content = response.json()['choices'][0]['message']['content']
        if not isinstance(content, str) or not content.strip():
            raise ValueError()
    except (httpx.HTTPError, ValueError, KeyError, IndexError, TypeError):
        raise ValueError('The model test failed. Check that the server is running, the model is loaded and the endpoint supports chat completions.') from None
    return {'connected': True, 'model': settings.model}


def save(settings, remember=True):
    global _active
    with _lock:
        if remember:
            SETTINGS_FILE.parent.mkdir(exist_ok=True)
            pending = SETTINGS_FILE.with_suffix('.tmp')
            pending.write_text(json.dumps({'base_url': settings.base_url, 'model': settings.model,
                                          'timeout': settings.timeout, 'enabled': settings.enabled,
                                          'mode': settings.mode}), encoding='utf-8')
            pending.replace(SETTINGS_FILE)
        elif SETTINGS_FILE.exists():
            SETTINGS_FILE.unlink()
        _active = settings
    return public()


def disable():
    return save(replace(current(), enabled=False))
