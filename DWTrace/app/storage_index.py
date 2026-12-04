"""Explicit JPA table/column declarations; no inferred SQL naming conventions."""
import hashlib
import re
from collections import defaultdict
from app.config import SOURCE_ROOT


def index_storage(evidence):
    wanted = {target for item in evidence.targets.values() for target in item['targets']}
    classes = {target.split('.')[0] for target in wanted}
    bindings = defaultdict(list)
    root = SOURCE_ROOT / 'commons/SerphyEntities/src/main/java'
    for path in root.rglob('*.java'):
        if path.stem not in classes:
            continue
        text = path.read_text(encoding='utf-8-sig', errors='replace')
        table = re.search(r'@Table\s*\(\s*name\s*=\s*"([A-Za-z0-9_]+)"', text)
        if not table:
            continue
        pattern = r'@Column\s*\(([^)]*)\)\s*(?:@\w+(?:\([^)]*\))?\s*)*public\s+[\w<>?, .]+\s+(?:get|is)([A-Z]\w*)\s*\(\s*\)'
        for match in re.finditer(pattern, text):
            column = re.search(r'\bname\s*=\s*"([A-Za-z0-9_]+)"', match[1])
            prop = match[2][0].lower()+match[2][1:]
            target = path.stem+'.'+prop
            if not column or target not in wanted:
                continue
            relative = path.relative_to(SOURCE_ROOT).as_posix()
            line = text.count('\n', 0, match.start())+1
            key = 'storage:'+hashlib.sha1((relative+str(line)).encode()).hexdigest()[:16]
            evidence.records[key] = {'id': key, 'title': table[1]+'.'+column[1], 'repository': 'dosewatch-all',
                'path': relative, 'line': line, 'kind': 'explicit JPA storage declaration',
                'excerpt': table[0]+'\n…\n'+text[match.start():match.end()],
                'note': 'Matched by model class and property name. Inherited properties, overrides and live schema drift are not resolved.'}
            bindings[target].append({'table': table[1], 'column': column[1], 'evidence': key})
    return bindings
