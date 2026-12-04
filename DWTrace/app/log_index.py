"""Index of logger calls in the DoseWatch source, so tags/fields/translators can be tied to the log lines that mention them.

These are statements that *can* be written, with their level and location. They are not captured runtime
output; use the logger name, level and message template to grep the real server log for a study.
"""
import re
from pathlib import Path
from threading import Lock

CALL = re.compile(r'\b(LOGGER|LOG|log|logger)\s*\.\s*(trace|debug|info|warn|error|errorWithLevelAwareExceptionLogging)\s*\(', re.S)
SKIP = ('/test/', '/target/', '/generated-sources/', '/node_modules/', '/.git/')
MAX_ARGS = 600
TAG_REFERENCE = re.compile(r'\b([0-9a-f]{4})\s*,\s*([0-9a-f]{4})\b|\b([0-9a-f]{8})\b')
MAX_CACHED_LOOKUPS = 4000


def statement(text, start):
    """Text of the call's arguments up to its balanced closing parenthesis (bounded)."""
    depth, quote, i = 1, None, start
    end = min(len(text), start + MAX_ARGS)
    while i < end:
        c = text[i]
        if quote:
            if c == '\\':
                i += 1
            elif c == quote:
                quote = None
        elif c in '"\'':
            quote = c
        elif c == '(':
            depth += 1
        elif c == ')':
            depth -= 1
            if depth == 0:
                break
        i += 1
    return ' '.join(text[start:i].split())


def literal(args):
    """Concatenated string literals of the call, used as the human-readable message template."""
    return ''.join(re.findall(r'"((?:\\.|[^"\\])*)"', args)).strip()


class LogIndex:
    def __init__(self, roots):
        self.roots = [Path(r) for r in roots if Path(r).exists()]
        self.entries, self.files, self.errors = [], 0, 0
        self.by_tag, self._lookups = {}, {}
        self._lock, self._built = Lock(), False

    def build(self):
        with self._lock:
            if self._built:
                return
            for root in self.roots:
                for path in root.rglob('*.java'):
                    posix = path.as_posix()
                    if any(s in posix for s in SKIP):
                        continue
                    try:
                        text = path.read_text(encoding='utf-8', errors='replace')
                    except OSError:
                        self.errors += 1
                        continue
                    if 'LOG' not in text and 'log.' not in text and 'logger' not in text:
                        continue
                    self.files += 1
                    for m in CALL.finditer(text):
                        args = statement(text, m.end())
                        message = literal(args)
                        if not message:
                            continue
                        entry = {'class': path.stem, 'file': posix.replace(root.parent.as_posix() + '/', ''),
                                 'line': text.count('\n', 0, m.start()) + 1, 'level': m.group(2).replace('errorWithLevelAwareExceptionLogging', 'error'),
                                 'message': message[:300], 'search': (message + ' ' + args).lower()}
                        self.entries.append(entry)
                        for ref in TAG_REFERENCE.finditer(entry['search']):
                            tag = (ref.group(1) + ref.group(2)) if ref.group(1) else ref.group(3)
                            self.by_tag.setdefault(tag, []).append(entry)
            self._built = True

    def search(self, q='', level='', limit=50, offset=0):
        self.build()
        words = q.lower().split()
        hits = [e for e in self.entries if (not level or e['level'] == level) and all(w in e['search'] for w in words)]
        return {'total': len(hits), 'offset': offset, 'rows': [self.public(e) for e in hits[offset:offset + limit]],
                'files_scanned': self.files, 'evidence': 'Direct source-code dependency: logger statements that can be emitted; not captured output.'}

    def for_fields(self, fields, tag_key='', limit=5):
        """Log statements naming one of the fields, or the tag (8-hex or (gggg,eeee) form). Tag lookups use an index; results are cached."""
        self.build()
        needles = [f.lower() for f in fields if f and len(f) > 3]
        last = tag_key.split('/')[-1].lower() if tag_key and re.fullmatch(r'[0-9A-F]{8}', tag_key.split('/')[-1]) else ''
        if not needles and not last:
            return []
        cache_key = (tuple(needles), last, limit)
        if cache_key in self._lookups:
            return self._lookups[cache_key]
        found, seen = [], set()
        for e in self.by_tag.get(last, []) if last else []:
            if id(e) not in seen:
                seen.add(id(e))
                found.append(self.public(e))
            if len(found) >= limit:
                break
        if needles and len(found) < limit:
            for e in self.entries:
                if id(e) not in seen and any(n in e['search'] for n in needles):
                    seen.add(id(e))
                    found.append(self.public(e))
                    if len(found) >= limit:
                        break
        if len(self._lookups) >= MAX_CACHED_LOOKUPS:
            self._lookups.clear()
        self._lookups[cache_key] = found
        return found

    @staticmethod
    def public(e):
        return {k: v for k, v in e.items() if k != 'search'}
