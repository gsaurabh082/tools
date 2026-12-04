"""Customer-facing usage index; source associations are never runtime claims."""
from collections import defaultdict
from app.storage_index import index_storage


class Lineage:
    def __init__(self, catalog, evidence, algorithms):
        self.catalog = catalog
        self.rows = []
        storage = index_storage(evidence)
        fields, tags = defaultdict(list), defaultdict(list)
        for key, item in algorithms.items.items():
            detail = algorithms.detail(key)
            for field in detail['inputs']:
                fields[field['name']].append({'id': key, 'label': item['label'],
                    'confidence': field['confidence'], 'evidence': field['evidence'],
                    'matched_via': field.get('properties') or []})
            for tag in item['direct_tags']:
                if tag['tag']:
                    tags[tag['tag']].append({'id': key, 'label': item['label'],
                        'confidence': 'direct tag reference in source; execution unconfirmed',
                        'roles': tag['roles'], 'evidence': tag['evidence'], 'matched_via': [tag['keyword']]})
        for rules in algorithms.field_rules.values():
            for rule in rules:
                target = evidence.targets.get(rule['name'], {})
                links = fields[rule['name']] + tags.get((rule['path'] or '').upper(), [])
                destinations = [b for t in target.get('targets', []) for b in storage.get(t, [])]
                self.rows.append(dict(rule, targets=target.get('targets', []),
                    storage=destinations,
                    computations=links, level=sorted({t.split('.')[0] for t in target.get('targets', [])}),
                    evidence=list(dict.fromkeys([rule['evidence_id']] + target.get('evidence_ids', []) + [b['evidence'] for b in destinations] +
                        [e for link in links for e in link['evidence']])),
                    storage_status='Model binding only; database persistence must be checked for the study'))
        mapped_tags = {(r['path'] or '').upper() for r in self.rows}
        for tag, links in tags.items():
            if tag not in mapped_tags:
                self.rows.append(dict(id='direct:'+tag, name='Direct DICOM source reference', path=tag,
                    formula=None, owner='Algorithm source', translator_id=None, modality=None,
                    targets=[], storage=[], level=[], computations=links,
                    evidence=list(dict.fromkeys(e for link in links for e in link['evidence'])),
                    storage_status='No translator-to-storage mapping indexed'))
        self.by_id = {row['id']: row for row in self.rows}

    def search(self, q='', translator_id=None, offset=0, limit=60):
        effective = {r['id'] for r in self.catalog.mappings(translator_id)} if translator_id is not None else None
        words = q.lower().split()
        matches = [r for r in self.rows if (effective is None or r['id'] in effective) and
                   all(w in ' '.join([r['name'], r['path'] or '', r['owner'], *r['targets'],
                       *(a['label'] for a in r['computations'])]).lower() for w in words)]
        return {'total': len(matches), 'offset': offset, 'rows': matches[offset:offset+limit],
                'coverage': 'Indexed dictionary definitions and source references. Model destinations are not proof of stored values. Candidate links require developer review; historical execution needs runtime evidence.'}

    def ranking(self):
        counts = defaultdict(lambda: {'definitions': 0, 'computations': set()})
        for row in self.rows:
            if not row['path']:
                continue
            counts[row['path']]['definitions'] += int(isinstance(row['id'], int))
            counts[row['path']]['computations'].update(a['label'] for a in row['computations'])
        return sorted([dict(tag=tag, definitions=v['definitions'], computations=sorted(v['computations']))
                       for tag, v in counts.items()], key=lambda r: (r['definitions'], r['tag']))
