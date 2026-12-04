"""Parse installer credential exports without persisting their contents."""
import json


def parse_export(text):
    decoder = json.JSONDecoder()
    remaining = text.lstrip('\ufeff \r\n\t')
    count = 0
    document = None
    while remaining:
        document, end = decoder.raw_decode(remaining)
        count += 1
        remaining = remaining[end:].lstrip()
    if not count or not isinstance(document, (dict, list)):
        raise ValueError('Invalid credential export')
    entries = []

    def visit(node, component='', depth=0):
        if depth > 30 or len(entries) > 200:
            raise ValueError('Credential export exceeds limits')
        if isinstance(node, list):
            for item in node:
                visit(item, component, depth + 1)
        elif isinstance(node, dict):
            component = str(node.get('name', component))[:200]
            if isinstance(node.get('password'), str) and isinstance(node.get('user'), str):
                entries.append({key: str(node.get(key, '')) for key in ('user', 'password', 'label', 'host')} | {'component': component})
            for key, value in node.items():
                if key != 'password' and isinstance(value, (dict, list)):
                    visit(value, component, depth + 1)
    visit(document)
    return document, entries, count
