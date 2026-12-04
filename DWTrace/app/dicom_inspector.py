import gzip
import io
import re
import warnings
from pydicom import dcmread
from pydicom.datadict import dictionary_description, tag_for_keyword

MAX_DECOMPRESSED = 32 * 1024 * 1024
RULES = {'D': 'Replace', 'Z': 'Empty / dummy', 'X': 'Remove', 'K': 'Keep', 'C': 'Clean', 'U': 'Replace UID'}


def tag_name(value):
    digits = re.sub(r'[^0-9a-fA-F]', '', value)
    try:
        tag = int(digits, 16) if len(digits) == 8 else tag_for_keyword(value)
        return dictionary_description(tag) if tag else value
    except (KeyError, ValueError):
        return value


def inspect_dicom(payload, reveal=False):
    if payload[:2] == b'\x1f\x8b':
        with gzip.GzipFile(fileobj=io.BytesIO(payload)) as compressed:
            payload = compressed.read(MAX_DECOMPRESSED + 1)
    if len(payload) > MAX_DECOMPRESSED:
        raise ValueError('Expanded DICOM exceeds the 32 MB inspection limit.')
    with warnings.catch_warnings():
        warnings.simplefilter('ignore')
        data = dcmread(io.BytesIO(payload), stop_before_pixels=True)
    entries, concepts = [], []
    truncated = False

    def visible(element):
        identifying = element.VR == 'PN' or element.tag.group == 0x0010 or element.keyword in {
            'AccessionNumber', 'InstitutionName', 'InstitutionAddress', 'StudyDescription', 'SeriesDescription',
            'ReferringPhysicianName', 'PatientID', 'OtherPatientIDs', 'TextValue'}
        if not reveal and identifying:
            return '[hidden — identifiers]'
        if isinstance(element.value, bytes):
            return f'[binary data: {len(element.value)} bytes]'
        text = str(element.value)
        return text[:500] + ('…' if len(text) > 500 else '')

    def walk(ds, path='', depth=0):
        nonlocal truncated
        if depth > 20:
            truncated = True
            return
        for element in ds:
            if len(entries) >= 5000:
                truncated = True
                return
            tag = f'{int(element.tag):08X}'
            current = f'{path}/{tag}' if path else tag
            entries.append({'tag': tag, 'name': element.name, 'vr': element.VR, 'path': current,
                            'value': f'{len(element.value)} items' if element.VR == 'SQ' else visible(element)})
            if element.VR == 'SQ':
                for i, item in enumerate(element.value):
                    walk(item, f'{current}[{i}]', depth + 1)

    def sr_walk(ds, names=(), depth=0):
        if depth > 20 or len(concepts) >= 5000:
            return
        if 'ConceptNameCodeSequence' in ds and ds.ConceptNameCodeSequence:
            names += (str(ds.ConceptNameCodeSequence[0].get('CodeMeaning', '')),)
            value = None
            if 'MeasuredValueSequence' in ds and ds.MeasuredValueSequence:
                value = str(ds.MeasuredValueSequence[0].get('NumericValue', ''))
            elif 'ConceptCodeSequence' in ds and ds.ConceptCodeSequence:
                value = str(ds.ConceptCodeSequence[0].get('CodeMeaning', ''))
            else:
                for key in ('UID', 'TextValue', 'DateTime', 'PersonName', 'Date', 'Time'):
                    if key in ds:
                        value = visible(ds.data_element(key))
                        break
            if value is not None:
                concepts.append({'path': '/'.join(names), 'value': value})
        for item in ds.get('ContentSequence', []):
            sr_walk(item, names, depth + 1)

    walk(data)
    sr_walk(data)
    return {'tags': entries, 'concepts': concepts, 'truncated': truncated, 'identifiers_hidden': not reveal,
            'note': 'Stored DICOM snapshot. Pixel bytes are omitted. Values are not a replay of translator formulas or historical tag removal.'}


def parse_profiles(configs, templates):
    result = []
    for template in templates:
        rules = []
        for line_no, line in enumerate(template['TEMPLATE_DATA'].splitlines(), 1):
            if line.startswith('#') or not line.strip() or line.lower().startswith('tag;'):
                continue
            parts = line.split(';')
            if len(parts) < 3:
                continue
            code = parts[2].strip().upper()
            rules.append({'tag': parts[0], 'name': tag_name(parts[0]), 'prefix': parts[1],
                          'rule': code, 'action': RULES.get(code, 'Replace (default)'),
                          'percent': parts[3] if len(parts) > 3 else '', 'line': line_no})
        result.append({'id': template['ID'], 'code': template['TEMPLATE_CODE'], 'rules': rules,
                       'configured_for': [c['FACILITY_KEY'] for c in configs if str(c['PARAM_VALUE']) == str(template['ID'])]})
    return {'profiles': result, 'evidence': ['export', 'deid-profile', 'deid-rules'],
            'note': 'Configured profile actions. These are not proof that anonymization ran on the selected study. Scope depends on export, facility, SOP class and runtime settings.'}
