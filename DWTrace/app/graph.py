import hashlib


def uid(prefix, value):
    return prefix + ':' + hashlib.sha1(value.encode()).hexdigest()[:12]


def translator_graph(catalog, evidence, key, field=None):
    translator = catalog.translators[key]
    mappings = catalog.mappings(key)
    algorithms = [a for a in evidence.algorithms() if a['modality'] == translator['MODALITY']]
    nodes, edges = [], []

    def node(id, label, kind, lane, **extra):
        if not any(n['id'] == id for n in nodes):
            nodes.append(dict(id=id, label=label, kind=kind, lane=lane, **extra))

    def edge(a, b, label, kind='configured', evidence_ids=None):
        if not any(e['source'] == a and e['target'] == b for e in edges):
            edges.append(dict(source=a, target=b, label=label, kind=kind, evidence=evidence_ids or []))

    if field:
        by_name = {m['name']: m for m in mappings}
        if field not in by_name:
            raise KeyError(field)
        visited = set()

        def visit(name, depth=0):
            id = uid('field', name)
            if name in visited:
                return id
            visited.add(name)
            m = by_name.get(name)
            if m:
                m = dict(m, target_mapping=evidence.targets.get(name))
            node(id, name, 'field', 2, mapping=m, description='Configured translator output; formula execution is not replayed.',
                 evidence=[m['evidence_id']] if m else [], status='configured' if m else 'unresolved reference')
            if m and m['path']:
                source_id = uid('tag', m['path'])
                node(source_id, m['path'], 'tag', 0, subtitle=m['vr'], evidence=[m['evidence_id']], description=m['kind'])
                edge(source_id, id, 'maps to', evidence_ids=[m['evidence_id']])
            if m and depth < 12:
                for dep in dict.fromkeys(m['dependencies']):
                    dep_id = visit(dep, depth + 1)
                    edge(dep_id, id, 'formula input', evidence_ids=[m['evidence_id']])
            return id

        selected = visit(field)
        target_mapping = evidence.targets.get(field)
        if target_mapping:
            node('target', 'DoseWatch entity fields', 'model', 3, inputs=target_mapping['targets'],
                 evidence=target_mapping['evidence_ids'], description='Explicit @AppliesTo / @Target declarations in FieldMapping.java bind this translator field to these model properties.')
            edge(selected, 'target', 'binds to model', evidence_ids=target_mapping['evidence_ids'])
        # Place dependencies one lane before the selected field, keeping cycles bounded.
        for n in nodes:
            if n['kind'] == 'field' and n['id'] != selected:
                n['lane'] = 1
        linked = False
        for algorithm in algorithms:
            if field in algorithm['inputs']:
                node(algorithm['id'], algorithm['label'], 'algorithm', 4, **{k: v for k, v in algorithm.items() if k not in ('id', 'label')})
                edge('target' if target_mapping else selected, algorithm['id'], 'documented dependency', 'source', algorithm['evidence'])
                linked = True
        if not linked:
            node('coverage', 'Downstream coverage', 'gap', 4, description='No downstream algorithm link has been curated for this field yet. This does not mean it is unused.', evidence=[])
            edge('target' if target_mapping else selected, 'coverage', 'not yet mapped', 'unknown')
    else:
        node('input', 'DICOM / RDSR input', 'input', 0, subtitle=translator['DATATYPE'], evidence=['dicom-parser', 'sr-parser'],
             description='A source view of the selected translator. A study snapshot can identify the translators recorded by DoseWatch.')
        node('translator', translator['CODE'], 'translator', 1, subtitle=f'{len(mappings)} effective mappings', evidence=['inheritance'],
             description='Resolves fields from this translator, then parent translators. Select a field below to inspect its tag path and formula.')
        edge('input', 'translator', 'extracts', evidence_ids=['dicom-parser', 'sr-parser'])
        for t in catalog.chain(key)[1:]:
            parent_id = 'parent:' + str(t['ID'])
            node(parent_id, t['CODE'], 'parent', 0, subtitle='Parent translator', evidence=['inheritance'], description='Supplies fields not defined by the selected child translator.')
            edge(parent_id, 'translator', 'inherits', evidence_ids=['inheritance'])
        for kind, label in [('DICOM tag', 'DICOM attributes'), ('SR concept', 'SR concepts'), ('formula', 'Derived fields')]:
            group = [m for m in mappings if m['kind'] == kind]
            if group:
                node(kind, label, 'field', 2, subtitle=f'{len(group)} configured mappings', evidence=[m['evidence_id'] for m in group[:3]],
                     description='Explore the mapping table below for every field, including inherited mappings and transformation formulas.')
                edge('translator', kind, 'defines')
        node('model', 'Study + series model', 'model', 3, subtitle='Persisted snapshot when selected', evidence=[],
             description='Database values are shown in the study evidence tab. Mapping-to-column coverage is not yet exhaustive.')
        for n in list(nodes):
            if n['lane'] == 2:
                edge(n['id'], 'model', 'integration stage', 'overview')
        for a in algorithms:
            node(a['id'], a['label'], 'algorithm', 4, **{k: v for k, v in a.items() if k not in ('id', 'label')})
            edge('model', a['id'], 'conditional computation', 'source', a['evidence'])
            output_id = a['id'] + ':result'
            node(output_id, a['outputs'][0], 'output', 5, subtitle='Execution unconfirmed',
                 description='Inspect persisted results for a selected study. Source connectivity alone does not establish execution.', evidence=a['evidence'])
            edge(a['id'], output_id, 'produces', 'source', a['evidence'])
        node('deid', 'Anonymized export', 'privacy', 1, subtitle='Conditional branch', evidence=['export', 'deid-profile', 'deid-rules'],
             description='When anonymized export is requested, the configured profile determines keep, remove, clean and replacement actions. Open the anonymization tab for live profile rules.')
        edge('input', 'deid', 'on anonymized export', 'source', ['export'])
    return {'nodes': nodes, 'edges': edges, 'mode': 'field' if field else 'overview',
            'note': 'Graph of configured rules and curated source dependencies. It is not a complete runtime call graph.'}
