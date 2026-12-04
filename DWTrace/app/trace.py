"""Study-wide tag trace: stored DICOM attributes joined to the translator rules that reference them.

Every relationship is configured or stored evidence, never an execution record. A tag that is
present and matched by a rule is "configured to be read"; DWTrace cannot prove the Java runtime
actually consumed it, and says so in each row's evidence label.
"""
import re
from collections import defaultdict
from app.dicom_inspector import inspect_dicom
from app import ingestion, selection

MAX_MESSAGES = 25
INDEX = re.compile(r'\[\d+\]')


def normalize(path):
    return INDEX.sub('', path or '').upper()


def rule_roles(mappings):
    """Index effective rules by normalized path and role (extracted / control / reference / formula input)."""
    by_name = {m['name']: m for m in mappings}
    index = defaultdict(list)

    def add(path, rule, role, via=None):
        if path:
            index[normalize(path)].append({'field': rule['name'], 'role': role, 'via': via, 'owner': rule['owner'],
                'inherited': rule['inherited'], 'kind': rule['kind'], 'formula': rule['formula'], 'rule_id': rule['id'],
                'evidence_id': rule['evidence_id'], 'cumulated': rule['cumulated'], 'repeated': rule['repeated']})

    for rule in mappings:
        if not rule['formula']:
            add(rule['path'], rule, 'extracted')
        for role, name in (('control', rule['control']), ('reference', rule['reference'])):
            target = by_name.get(name)
            if target:
                add(target['path'], rule, role, via=name)
        for dep in rule['dependencies']:
            target = by_name.get(dep)
            if target:
                add(target['path'], rule, 'formula input', via=dep)
    return index


def classify(entry_roles, computations):
    roles = {r['role'] for r in entry_roles}
    if 'extracted' in roles:
        return 'Configured: extracted into a model field'
    if roles:
        return 'Configured: used as ' + ' / '.join(sorted(roles)) + ' by another rule'
    if computations:
        return 'Source references this tag; no translator rule maps it'
    return 'Present in payload; no rule or source reference found'


def trace_message(inspected, mappings, lineage_by_id, index=None):
    index = index if index is not None else rule_roles(mappings)
    seen, rows = set(), []
    for entry in inspected['tags']:
        key = normalize(entry['path'])
        seen.add(key)
        roles = index.get(key, [])
        direct = lineage_by_id.get('direct:' + key, {}).get('computations', [])
        computations = {}
        storage = []
        for r in roles:
            row = lineage_by_id.get(r['rule_id'], {})
            for c in row.get('computations', []):
                computations[c['id']] = c['label']
            storage.extend(f"{b['table']}.{b['column']}" for b in row.get('storage', []))
        for c in direct:
            computations[c['id']] = c['label']
        rows.append({'path': entry['path'], 'key': key, 'tag': entry['tag'], 'name': entry['name'], 'vr': entry['vr'],
                     'value': entry['value'], 'rules': roles, 'computations': sorted(computations.values()),
                     'storage': sorted(set(storage)), 'status': classify(roles, computations)})
    concepts = {c['path'].upper() for c in inspected['concepts']}
    expected = []
    for rule in mappings:
        if rule['formula'] or not rule['path']:
            continue
        if rule['kind'] == 'SR concept':
            present = any(c.endswith(rule['path'].upper()) or rule['path'].upper().endswith(c) for c in concepts)
        else:
            present = normalize(rule['path']) in seen
        if not present:
            expected.append({'field': rule['name'], 'path': rule['path'], 'kind': rule['kind'], 'owner': rule['owner'],
                             'inherited': rule['inherited'], 'evidence_id': rule['evidence_id'], 'controlled': bool(rule['control'])})
    return rows, expected


def runtime_block(events, study_uid, tag_rows):
    """Attach runtime evidence to each tag row (in place) and list reads of tags that are not in the retained payloads."""
    summary = events.study_summary(study_uid) if events is not None else {
        'status': 'Unknown', 'reason': 'Runtime tracing is not connected.', 'tags': {}, 'events': 0}
    seen = set()
    for row in tag_rows:
        hit = summary['tags'].get(row['key'])
        if hit:
            seen.add(row['key'])
            row['runtime'] = dict(hit, label='Observed at runtime')
        elif summary['status'] == 'Observed':
            row['runtime'] = {'label': 'No read event recorded', 'detail': 'Tracing covered this study but no translator read of this tag was recorded.'}
        else:
            row['runtime'] = {'label': 'Unknown', 'detail': summary['reason']}
    attempted_absent = [dict(t, key=k) for k, t in summary['tags'].items() if k not in seen and not k.startswith('formula:')]
    return {'status': summary['status'], 'reason': summary['reason'], 'events': summary['events'],
            'attempted_not_in_payload': sorted(attempted_absent, key=lambda t: t['key']),
            'formula_reads': sorted((t for k, t in summary['tags'].items() if k.startswith('formula:')), key=lambda t: t['elements']),
            'tags_observed': len(seen)}


def study_trace(snapshot, fetch, catalog, lineage, reveal=False, limit=MAX_MESSAGES, logs=None, events=None):
    """Aggregate tag evidence over a study's retained messages. `fetch(message_id)` returns raw payload bytes."""
    by_code = {t['CODE']: t['ID'] for t in catalog.translators.values()}
    messages, tags, missing, meta, notes = [], {}, defaultdict(set), {}, []
    candidates = snapshot['messages']
    for m in candidates[:limit]:
        recorded = m['TRANSLATOR_CODE']
        code = recorded or snapshot.get('primary_translator_code')
        item = {'id': m['ID'], 'type': m['MESSAGE_TYPE'], 'translator_code': code,
                'translator_source': 'message' if recorded else ('study' if code else 'none'),
                'stage': m['PROCESSING_STAGE'], 'return_code': m['PROCESSING_RETURN_CODE'], 'tags': 0, 'unmatched': 0,
                'ingestion': ingestion.classify(m['PROCESSING_STAGE'], m['PROCESSING_RETURN_CODE'])}
        key = by_code.get(code)
        item['translator_resolved'] = key is not None
        item['selection'] = selection.resolve(catalog, m.get('MANUFACTURERS_MODEL_NAME'), snapshot['study'].get('MODALITY'),
                                              m['MESSAGE_TYPE'], recorded=code)
        item['directives'] = selection.directives(catalog, key)
        try:
            inspected = inspect_dicom(fetch(m['ID']), reveal)
        except Exception as exc:
            item['error'] = str(exc) if isinstance(exc, ValueError) else 'Stored payload could not be read.'
            messages.append(item)
            continue
        mappings = catalog.mappings(key) if key is not None else []
        rows, expected = trace_message(inspected, mappings, lineage.by_id)
        item['tags'] = len(rows)
        item['truncated'] = inspected['truncated']
        for r in rows:
            agg = tags.setdefault(r['key'], {'key': r['key'], 'tag': r['tag'], 'name': r['name'], 'vr': r['vr'], 'path': r['key'],
                'messages': [], 'rules': {}, 'computations': set(), 'storage': set(), 'status': r['status'], 'sample': r['value'], 'logs': []})
            agg['messages'].append(m['ID'])
            for rule in r['rules']:
                agg['rules'][(rule['field'], rule['role'])] = rule
            agg['computations'].update(r['computations'])
            agg['storage'].update(r['storage'])
            if logs is not None and not agg['logs']:
                agg['logs'] = logs.for_fields([x['field'] for x in r['rules']], r['key'], limit=5)
            if r['rules']:
                agg['status'] = r['status']
        if key is None:
            item['unmatched'] = len(rows)
            notes.append(f"Message {m['ID']}: translator {code or 'unrecorded'} not in the local dictionary; rules cannot be applied.")
        for e in expected:
            missing[(e['field'], e['path'])].add(m['ID'])
            meta[(e['field'], e['path'])] = e
        messages.append(item)
    tag_rows = sorted(({**t, 'messages': sorted(set(t['messages'])), 'rules': list(t['rules'].values()),
                        'computations': sorted(t['computations']), 'storage': sorted(t['storage'])} for t in tags.values()),
                      key=lambda t: (t['key']))
    absent = sorted(({**meta[k], 'absent_in': sorted(v)} for k, v in missing.items()), key=lambda e: e['field'].lower())
    runtime = runtime_block(events, snapshot['study'].get('STUDY_INSTANCE_UID'), tag_rows)
    runtime_ingestion = events.ingestion_for_study(snapshot['study'].get('STUDY_INSTANCE_UID')) if events is not None else {
        'status': 'Unknown', 'reason': 'Runtime tracing is not connected.', 'events': []}
    summary = defaultdict(int)
    for t in tag_rows:
        summary[t['status']] += 1
    ingestion_summary = ingestion.summarize([{'stage': m['PROCESSING_STAGE'], 'return_code': m['PROCESSING_RETURN_CODE'], 'messages': 1}
                                            for m in candidates])
    return {'study_id': snapshot['study']['ID'], 'ingestion': ingestion_summary, 'messages': messages, 'tags': tag_rows, 'expected_but_absent': absent,
            'summary': dict(summary), 'runtime': runtime, 'runtime_ingestion': runtime_ingestion, 'messages_total': len(candidates), 'messages_inspected': len(messages),
            'truncated': len(candidates) > limit, 'notes': notes,
            'extra_translators_note': 'Translator Switch/List directives can redirect or add translators at runtime; they depend on message content and are listed per message, not replayed.',
            'evidence_level': 'Stored payloads joined to local dictionary rules (configured/stored; not runtime consumption)',
            'limitations': ['Removed or filtered attributes cannot be recovered from the retained payload.',
                            'A rule matching a present tag shows configuration, not proof the runtime read the value.',
                            'Local dictionary rules may differ from the rules deployed when the study was processed.',
                            'Rules with formulas are traced through their inputs; formulas are not replayed.',
                            'Absence only covers rules whose path is a literal DICOM tag or SR path; relative/reference-scoped rules may be reported absent when present under a different scope.']}
