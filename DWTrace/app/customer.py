"""Deterministic customer explanations assembled from indexed and persisted evidence."""
from collections import Counter
from datetime import datetime, timezone
import re
from app import database


def category(name):
    name = name.lower()
    for label, words in [
        ('Dose and exposure', ('dose', 'ctdi', 'dlp', 'kvp', 'exposure', 'current', 'mas')),
        ('Image geometry', ('pixel', 'slice', 'spacing', 'diameter', 'angle', 'position', 'rescale', 'thickness')),
        ('Patient and study context', ('patient', 'study', 'age', 'sex', 'weight', 'height', 'size')),
        ('Device and protocol', ('manufacturer', 'model', 'device', 'protocol', 'station', 'filter')),
    ]:
        if any(word in name for word in words):
            return label
    return 'Other mapped data'


def overview(state, translator_id=None, study_id=None):
    snapshot, db_error = None, None
    if study_id is not None:
        try:
            snapshot = database.study_snapshot(study_id)
            if snapshot is None:
                db_error = 'Study not found in the connected database.'
        except database.DatabaseUnavailable as exc:
            db_error = str(exc)
    codes, missing, ids = [], [], []
    if snapshot:
        codes = snapshot['translator_codes']
        for code in codes:
            item = state.catalog.find(code)
            if item:
                ids.append(item['ID'])
            else:
                missing.append(code)
        scope = 'Effective rules for translators recorded on the selected study'
    elif study_id is not None:
        scope = 'Study unavailable; no study-specific mappings inferred'
    elif translator_id is not None:
        if translator_id not in state.catalog.translators:
            raise ValueError('Unknown translator.')
        ids = [translator_id]
        codes = [state.catalog.translators[translator_id]['CODE']]
        scope = 'Effective rules for the selected translator'
    else:
        scope = 'All indexed dictionary definitions and direct source references'
    effective = {}
    for key in ids:
        for rule in state.catalog.mappings(key):
            effective[rule['id']] = rule
    rows = [state.lineage.by_id[key] for key in effective if key in state.lineage.by_id] if ids else (
        state.lineage.rows if study_id is None and translator_id is None else [])
    data = []
    for row in rows:
        rule = effective.get(row['id'], {})
        computations = list({(a['id'], a['confidence']): {
            'id': a['id'], 'label': a['label'], 'confidence': a['confidence'],
            'purpose': (state.algorithms.items[a['id']].get('curated') or {}).get('description',
                         'Source references link this data to the indexed family. Its exact role needs source review.')
        } for a in row['computations']}.values())
        data.append({'id': row['id'], 'field': row['name'], 'tag': row['path'], 'category': category(row['name']),
            'translator': row['owner'], 'targets': row['targets'], 'storage': row['storage'],
            'how': 'Configured formula derives a value from inputs.' if row['formula'] else
                   'Configured extraction reads the source path.' if isinstance(row['id'], int) else 'Algorithm code references this tag directly.',
            'formula': row['formula'], 'dependencies': rule.get('dependencies', re.findall(r'<([^<>]+)>', row['formula'] or '')),
            'computations': computations, 'evidence': row['evidence']})
    data.sort(key=lambda row: (not bool(row['computations']), row['category'], row['field']))
    linked = sum(bool(row['computations']) for row in data)
    storage = sum(bool(row['storage']) for row in data)
    tags = len({row['tag'] for row in data if row['tag']})
    arrived = (f"The selected study has {len(snapshot['messages'])} retained DICOM messages and "
               f"{len(snapshot['series'])} series. Inspect a stored message to see its retained tags and values."
               if snapshot else (db_error or 'Select a study to see its recorded messages; stored tag values require explicit message inspection.'))
    prepared = [
        {'id': 'arrived', 'question': 'What arrived?', 'answer': arrived, 'view': 'study',
         'basis': 'Persisted message and series records; tag values are not included here'},
        {'id': 'used_for', 'question': 'What did DoseWatch use it for?',
         'answer': f"The index covers {len(data)} mapping and source-reference rows across {tags} distinct source paths. "
                   f"{linked} rows have direct, curated or candidate computation associations; inspect each association and its confidence.",
         'view': 'algorithms', 'basis': 'Configured mappings and source dependencies, not historical execution'},
        {'id': 'stored', 'question': 'Where is the value stored?',
         'answer': f"{storage} rows have explicit storage declarations; {len(data)-storage} have no indexed table or column declaration. "
                   'A source declaration does not confirm a value was stored for this study.',
         'view': 'usage', 'basis': 'Source storage declarations, not observed values'},
        {'id': 'missing', 'question': 'What evidence is missing?',
         'answer': f"{len(data)-linked} rows have no indexed computation association and {len(data)-storage} have no explicit storage declaration. "
                   'Historical per-tag execution, values discarded before persistence and complete service correlation remain unconfirmed.'
                   + (' A missing result row does not prove a calculation failed or was skipped.' if snapshot else ''),
         'view': 'study', 'basis': 'Indexed coverage gaps and documented limits of persisted snapshots'},
    ]
    observations = None
    if snapshot:
        groups = [{'name': key, 'rows': len(value)} for key, value in snapshot['results'].items()]
        stages = dict(Counter(str(m.get('PROCESSING_STAGE') or 'Unspecified') for m in snapshot['messages']))
        observations = {'study_id': snapshot['study']['ID'], 'modality': snapshot['study']['MODALITY'],
            'messages': len(snapshot['messages']), 'series': len(snapshot['series']), 'result_groups': groups,
            'processing_stages': stages, 'truncated': snapshot['truncated'], 'limitations': snapshot['limitations']}
    return {'generated_at': datetime.now(timezone.utc).isoformat(), 'scope': scope, 'translator_codes': codes,
            'missing_translators': missing, 'study': observations, 'database_error': db_error,
            'counts': {'rows': len(data), 'paths': tags, 'with_computation_links': linked, 'with_storage_declarations': storage},
            'categories': dict(Counter(r['category'] for r in data)), 'answers': prepared,
            'gaps': [f'{len(data)-linked} rows have no indexed downstream computation association.',
                     f'{len(data)-storage} rows have no explicit storage declaration in the index.',
                     'Historical per-tag execution, discarded input values and complete service correlation remain unconfirmed.']
                    + ([f"Recorded translators absent from source: {', '.join(missing)}"] if missing else []),
            'data': data}


def evidence_bundle(state, question, translator_id=None, study_id=None):
    summary = overview(state, translator_id, study_id)
    tokens = [w for w in re.findall(r'[a-z0-9]+', question.lower()) if len(w) > 2 and w not in
              {'the', 'which', 'what', 'does', 'this', 'that', 'with', 'for', 'and', 'are', 'used', 'data', 'tags', 'dosewatch'}]
    ranked = sorted(summary['data'], key=lambda r: -sum(w in json_text(r) for w in tokens))
    summary['data'] = ranked[:14]
    summary['data_truncated'] = summary['counts']['rows'] > len(summary['data'])
    return summary


def json_text(row):
    return ' '.join([row['field'], row['tag'] or '', *row['targets'], *(a['label'] for a in row['computations'])]).lower()
