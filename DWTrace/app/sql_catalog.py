"""Read INSERT data from the dictionary dump. SQL and formulas are never executed."""
import bisect
import re
from collections import defaultdict
from pathlib import Path

HEADER = re.compile(r'INSERT\s+INTO\s+`(\w+)`\s*\(([^)]+)\)\s*VALUES\s*', re.I)
TOKEN = re.compile(r"\s*('(?:\\.|''|[^'\\])*'|NULL|true|false|-?\d+(?:\.\d+)?|[(),;])", re.I)


# Tables that decide which translator handles a message (device mapping, configuration, series rules).
SELECTION_TABLES = {'sdm_dcm_mapping', 'supported_device_model', 'manufacturer', 'series_match_criterion', 'series_image_filter'}


def decode(token):
    if token.startswith("'"):
        value = token[1:-1].replace("''", "'")
        escapes = {'n': '\n', 'r': '\r', 't': '\t', '0': '\0', 'b': '\b', 'Z': '\x1a'}
        return re.sub(r'\\(.)', lambda m: escapes.get(m[1], m[1]), value, flags=re.S)
    if token.lower() == 'null':
        return None
    if token.lower() in ('true', 'false'):
        return token.lower() == 'true'
    return float(token) if '.' in token else int(token)


def inserts(text, tables):
    newlines = [m.start() for m in re.finditer('\n', text)]
    for header in HEADER.finditer(text):
        table = header[1].lower()
        if table not in tables:
            continue
        columns = re.findall(r'`([^`]+)`', header[2])
        pos, values, row_start = header.end(), None, None
        while pos < len(text):
            comment = re.match(r'\s*(?:--[^\n]*(?:\n|$)|/\*.*?\*/)', text[pos:pos + 8192], re.S)
            if comment:
                pos += comment.end()
                continue
            token = TOKEN.match(text, pos)
            if not token:
                raise ValueError(f'Unsupported SQL data at offset {pos} in {table}')
            pos = token.end()
            value = token[1]
            if value == ';':
                break
            if value == '(':
                values, row_start = [], token.start(1)
            elif value == ')':
                if values is None or len(values) != len(columns):
                    raise ValueError(f'Column count mismatch in {table} at {row_start}')
                yield table, dict(zip(columns, values)), bisect.bisect_left(newlines, row_start) + 1
                values = None
            elif value != ',':
                if values is None:
                    raise ValueError(f'Value outside tuple in {table}')
                values.append(decode(value))


class Catalog:
    def __init__(self, root: Path):
        self.path = root / 'src/main/resources/thesaurus.sql'
        self.translators, self.dictionary, self.elements = {}, {}, {}
        self.by_translator = defaultdict(list)
        self.selection = defaultdict(list)
        self.warnings = []
        if not self.path.exists():
            self.warnings.append('Dictionary dump unavailable; configure DWTRACE_DICTIONARIES_ROOT.')
            return
        text = self.path.read_text(encoding='utf-8-sig')
        for table, row, line in inserts(text, {'translator', 'translator_element', 'dictionnary_element', *SELECTION_TABLES}):
            row['_line'] = line
            if table == 'translator':
                self.translators[row['ID']] = row
            elif table == 'dictionnary_element':
                self.dictionary[row['ID']] = row
            elif table in SELECTION_TABLES:
                self.selection[table].append(row)
            else:
                self.elements[row['ID']] = row
                self.by_translator[row['TRANSLATOR_KEY']].append(row)
        configuration = root / 'src/main/resources/translator_configuration.sql'
        if configuration.exists():
            for table, row, line in inserts(configuration.read_text(encoding='utf-8-sig'), {'translator_configuration'}):
                self.selection[table].append(dict(row, _line=line))
        else:
            self.warnings.append('translator_configuration.sql unavailable; translator selection cannot be resolved.')

    def find(self, code):
        return next((t for t in self.translators.values() if t['CODE'] == code), None)

    def chain(self, key):
        result, seen = [], set()
        while key is not None and key in self.translators and key not in seen:
            seen.add(key)
            result.append(self.translators[key])
            key = self.translators[key]['PARENT_TRANSLATOR_KEY']
        return result

    def mappings(self, key):
        # DoseWatch resolves the child first, then walks its parents by ELEMENT_NAME.
        resolved = {}
        for translator in self.chain(key):
            own = {r['ELEMENT_NAME']: r for r in self.by_translator[translator['ID']]}
            for row in own.values():
                name = row['ELEMENT_NAME']
                if name in resolved:
                    continue
                dictionary = self.dictionary.get(row['DICTIONNARY_ELEMENT_KEY'], {})
                resolved[name] = {
                    'id': row['ID'], 'name': name, 'path': dictionary.get('DICOM_TAG'),
                    'vr': row.get('OVERRIDE_VR') or dictionary.get('VR'),
                    'formula': row['FORMULA'], 'dependencies': re.findall(r'<([^<>]+)>', row['FORMULA'] or ''),
                    'owner': translator['CODE'], 'inherited': translator['ID'] != key,
                    'reference': row['REFERENCE_ELEMENT'], 'control': row['CONTROL_ELEMENT'],
                    'relative_path': row['IS_REF_RELATIVE_PATH'], 'reference_level': row['REFERENCE_ELEMENT_LEVEL'],
                    'cumulated': bool(row['CUMULATED_VALUE']), 'separator': row['FORMULA_SEPARATOR'],
                    'repeated': bool(row.get('GET_ALL_REPEATED_VALUES')), 'line': row['_line'],
                    'evidence_id': f'element:{row["ID"]}',
                    'kind': 'formula' if row['FORMULA'] else ('SR concept' if dictionary.get('VR') == 'SR' else 'DICOM tag'),
                }
        return sorted(resolved.values(), key=lambda r: r['name'].lower())

    def listing(self, query='', modality=''):
        return [dict(id=t['ID'], code=t['CODE'], description=t['DESCRIPTION'], modality=t['MODALITY'],
                     datatype=t['DATATYPE'], manufacturer=t['CONSTRUCTOR'], model=t['MODEL'],
                     parent=t['PARENT_TRANSLATOR_KEY'], own_mappings=len(self.by_translator[t['ID']]))
                for t in self.translators.values()
                if (not modality or t['MODALITY'] == modality)
                and query.lower() in ' '.join(str(t.get(k) or '') for k in ('CODE', 'DESCRIPTION', 'CONSTRUCTOR', 'MODEL')).lower()]

    def evidence(self, element_id):
        row = self.elements.get(element_id)
        if row is None:
            return None
        dictionary = self.dictionary.get(row['DICTIONNARY_ELEMENT_KEY'])
        return {'id': f'element:{element_id}', 'repository': 'Dictionaries',
                'path': 'src/main/resources/thesaurus.sql', 'line': row['_line'],
                'title': row['ELEMENT_NAME'], 'kind': 'dictionary rule',
                'excerpt': '\n'.join(f'{k}: {v}' for k, v in row.items() if not k.startswith('_'))
                           + (f'\nDICOM_TAG: {dictionary["DICOM_TAG"]}\nVR: {dictionary["VR"]}' if dictionary else ''),
                'note': 'Decoded INSERT tuple; line refers to the SQL dump. This is a configured mapping, not a record of execution.'}
