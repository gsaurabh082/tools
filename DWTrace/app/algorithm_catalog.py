"""Discover calculation families and index source references without claiming runtime execution."""
from collections import defaultdict
import hashlib
from pathlib import Path
import re
from pydicom.datadict import tag_for_keyword
from app.source_evidence import CORE, DUKE, SDM
from app.algorithm_documents import for_family


def code_only(text):
    pattern = r'"""[\s\S]*?"""|"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\'|//[^\n]*|/\*[\s\S]*?\*/'
    return re.sub(pattern, lambda m: re.sub(r'[^\n]', ' ', m[0]), text)


class AlgorithmCatalog:
    def __init__(self, root, catalog, evidence):
        self.root, self.catalog, self.evidence = root, catalog, evidence
        self.items = {}
        self.field_rules = defaultdict(list)
        self.properties = defaultdict(set)
        for name, mapping in evidence.targets.items():
            for target in mapping['targets']:
                self.properties[target.rsplit('.', 1)[-1].lower()].add(name)
        for row in catalog.elements.values():
            translator = catalog.translators.get(row['TRANSLATOR_KEY'])
            if not translator:
                continue
            dic = catalog.dictionary.get(row['DICTIONNARY_ELEMENT_KEY'], {})
            self.field_rules[row['ELEMENT_NAME']].append({
                'name': row['ELEMENT_NAME'], 'id': row['ID'], 'path': dic.get('DICOM_TAG'),
                'vr': row['OVERRIDE_VR'] or dic.get('VR'), 'formula': row['FORMULA'],
                'owner': translator['CODE'], 'translator_id': translator['ID'], 'modality': translator['MODALITY'],
                'evidence_id': f'element:{row["ID"]}'})
        curated = {item['id']: item for item in evidence.algorithms()}
        groups = {
            'gst': ('GST · Global study timeline', ['dose/global-study-timeline/src/main/java', 'dose/global-study-timeline-database/src/main/java', 'dose/dose-application/src/main/java/com/ge/health/services/dose/application/globalstudytimeline']),
            'ge-media': ('GE Media · media storage integration', ['dose/dose-application/src/main/java/com/ge/health/services/dose/application/mediastorage']),
            'duke': ('Duke organ dose', [str(Path(DUKE).parent)]),
            'skin': ('Skin dose map', [CORE + 'sdm', 'dosewatch/Libs/SkinDoseMap/src/main/java']),
            'water': ('Water equivalent / SSDE', [CORE + 'waterequivalent']),
            'organ-nm': ('NM organ dose', ['dosewatch/Libs/OrganDoseNM/src/main/java']),
            'calculated-values': ('Calculated values', ['dosewatch/Libs/DoseWatchCalculatedValues/src/main/java']),
            'image-processing': ('Image processing', ['dosewatch/Libs/DoseWatchImage/src/main/java']),
            'objective-iq': ('ObjectiveIQ · image quality / noise', ['dose/dose-objectiveiq/src/main/java', 'dose/dose-objectiveiq-database/src/main/java', 'dose/dose-application/src/main/java/com/ge/health/services/dose/application/objectiveiq']),
            'localizer-computation': ('Localizer computation', ['dose/dose-application/src/main/java/com/ge/health/services/dose/application/localizercomputation']),
            'blind-acquisition': ('Blind acquisition', ['dose/dose-application/src/main/java/com/ge/health/services/dose/application/blindacquisition']),
        }
        names = {'ssde': 'SSDE diameter', 'anatomicalstages': 'Anatomical stage detection',
                 'patientcontourdetection': 'Patient contour detection', 'qualitymetrics': 'Quality metrics',
                 'targetregionmetrics': 'Target region metrics', 'organdose': 'Organ dose orchestration', 'imagerenderer': 'Image rendering'}
        core_root = root / CORE
        if core_root.exists():
            for folder in sorted(core_root.iterdir()):
                if folder.is_dir() and folder.name not in ('exceptions', 'sdm', 'waterequivalent'):
                    groups['core-' + folder.name] = (names.get(folder.name, folder.name), [folder.relative_to(root).as_posix()])
        methods = root / Path(DUKE).parent.parent
        if methods.exists():
            for folder in sorted(methods.iterdir()):
                if folder.is_dir() and folder.name != 'dukev3':
                    groups['organ-' + folder.name] = ('Organ dose · ' + folder.name, [folder.relative_to(root).as_posix()])
        for key, (label, directories) in groups.items():
            files = sorted({p for directory in directories for p in (root / directory).rglob('*.java')})
            if not files:
                continue
            item = {'id': key, 'label': label, 'directories': directories, 'files': [], 'direct_tags': {},
                    'field_reads': {}, 'model_reads': {}, 'event_references': set(), 'curated': curated.get(key)}
            for file in files:
                self.scan(item, file)
            item['direct_tags'] = sorted(item['direct_tags'].values(), key=lambda x: x['keyword'])
            item['field_reads'] = sorted(item['field_reads'].values(), key=lambda x: x['name'])
            item['model_reads'] = sorted(item['model_reads'].values(), key=lambda x: x['property'])
            item['event_references'] = sorted(item['event_references'])
            self.items[key] = item

    def scan(self, item, file):
        text = file.read_text(encoding='utf-8-sig', errors='replace')
        code = code_only(text)
        lines = text.splitlines()
        path = file.relative_to(self.root).as_posix()
        class_key = 'algorithm:' + hashlib.sha1(path.encode()).hexdigest()[:16]
        anchor = re.search(r'\b(?:class|interface|enum)\s+\w+', code)
        line = code.count('\n', 0, anchor.start()) + 1 if anchor else 1
        self.evidence.records[class_key] = {'id': class_key, 'title': file.stem, 'repository': 'dosewatch-all',
                                          'path': path, 'line': line, 'kind': 'algorithm source inventory',
                                          'excerpt': '\n'.join(lines[line-1:line+30])}
        item['files'].append({'path': path, 'class': file.stem, 'evidence': class_key})

        def reference(start, label):
            line = code.count('\n', 0, start) + 1
            key = class_key + ':' + str(line)
            self.evidence.records[key] = {'id': key, 'title': f'{file.stem} · {label}', 'repository': 'dosewatch-all',
                                         'path': path, 'line': max(1, line-2), 'kind': 'static source reference',
                                         'excerpt': '\n'.join(lines[max(0, line-3):line+3])}
            return key

        for match in re.finditer(r'\bTag\.([A-Za-z]\w*)', code):
            keyword = match[1]
            value = tag_for_keyword(keyword)
            line_start = code.rfind('\n', 0, match.start()) + 1
            before = code[line_start:match.start()]
            role = 'write / remove reference' if re.search(r'\.(?:set\w*|remove\w*)\s*\([^;]*$', before) else 'read / source reference'
            tag = item['direct_tags'].setdefault(keyword, {'keyword': keyword, 'tag': f'{value:08X}' if value is not None else None, 'roles': [], 'evidence': []})
            if role not in tag['roles']:
                tag['roles'].append(role)
            ref = reference(match.start(), keyword)
            if ref not in tag['evidence']:
                tag['evidence'].append(ref)
        for match in re.finditer(r'\.get([A-Z]\w*)\s*\(', code):
            prop = match[1][0].lower() + match[1][1:]
            ref = reference(match.start(), 'get' + match[1])
            read = item['model_reads'].setdefault(prop, {'property': prop, 'getter': 'get' + match[1], 'evidence': []})
            if ref not in read['evidence']:
                read['evidence'].append(ref)
            for name in sorted(self.properties.get(prop.lower(), [])):
                field = item['field_reads'].setdefault(name, {'name': name, 'properties': [], 'evidence': [],
                                                            'confidence': 'candidate — matching property name; receiver type unverified'})
                if prop not in field['properties']:
                    field['properties'].append(prop)
                if ref not in field['evidence']:
                    field['evidence'].append(ref)
        item['event_references'].update(re.findall(r'\bComputationEvent\.([A-Z][A-Z_]+)', code))

    def listing(self):
        return [{'id': a['id'], 'label': a['label'], 'files': len(a['files']), 'direct_tags': len(a['direct_tags']),
                 'candidate_fields': len(a['field_reads']), 'curated': bool(a['curated'])} for a in self.items.values()]

    def detail(self, key, translator_id=None):
        item = self.items[key]
        fields = {f['name']: dict(f) for f in item['field_reads']}
        if item['curated']:
            for name in item['curated']['inputs']:
                field = fields.setdefault(name, {'name': name, 'properties': [], 'evidence': []})
                field['confidence'] = 'curated dependency — see algorithm evidence'
                field['evidence'] = list(dict.fromkeys(field['evidence'] + item['curated']['evidence']))
        selected = self.catalog.mappings(translator_id) if translator_id is not None else None
        mappings = []
        for name in fields:
            rules = [m for m in selected if m['name'] == name] if selected is not None else self.field_rules.get(name, [])
            for rule in rules:
                mappings.append(dict(rule, confidence=fields[name]['confidence'], read_evidence=fields[name]['evidence'],
                                     target_mapping=self.evidence.targets.get(name)))
        return dict(item, documents=for_family(key), inputs=list(fields.values()), mappings=mappings, translator_id=translator_id,
                    coverage='Static source inventory of the listed modules. Direct tags are references in code; getter-to-field matches are candidates, not verified execution or complete transitive data flow. No matches does not mean no DICOM dependency.')
