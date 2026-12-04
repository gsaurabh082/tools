"""Allowlisted local algorithm notes, distinct from source and runtime evidence."""
import json
from pathlib import Path
from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse
from app.config import BASE

router = APIRouter(prefix='/api/algorithm-documents')
CATALOG = BASE / 'data/algorithm-documents/catalog.json'


def documents(include_pages=False):
    items = json.loads(CATALOG.read_text(encoding='utf-8')) if CATALOG.exists() else []
    return [{k: v for k, v in x.items() if k != 'source_path' and (include_pages or k != 'pages')}
            for x in items]


def for_family(key):
    return [d for d in documents() if key in d['families'] or
            ('organ-' in d['families'] and key.startswith('organ-') and key != 'organ-nm')]


@router.get('')
def listing():
    return {'documents': documents(), 'evidence': 'Documented requirements; not runtime evidence'}


@router.get('/{key}/page/{page}')
def page_detail(key: str, page: int):
    doc = next((d for d in documents(True) if d['id'] == key), None)
    if not doc or page < 1 or page > doc['page_count']:
        raise HTTPException(404, 'Document page not found.')
    return {'id': key, 'file': doc['file'], 'page': page, 'text': doc['pages'][page - 1]['text'],
            'evidence': doc['evidence'], 'note': 'Extracted text can contain unreadable glyphs or truncated code; inspect the original PDF.'}


@router.get('/{key}/pdf')
def original_pdf(key: str):
    items = json.loads(CATALOG.read_text(encoding='utf-8')) if CATALOG.exists() else []
    doc = next((d for d in items if d['id'] == key), None)
    if not doc or not Path(doc['source_path']).is_file():
        raise HTTPException(404, 'Original document unavailable.')
    return FileResponse(doc['source_path'], media_type='application/pdf',
                        headers={'Content-Disposition': 'inline'})
