"""Translator selection evidence from the dictionary (device mapping -> translator_configuration).

Mirrors the lookup keys used by the Java TranslatorUtils.findTranslator, but cannot replay it: the
device record (AE), integration mode and software version used at processing time are not stored on
the message. Candidates are therefore configured evidence, and an ambiguous result stays unresolved.
"""
DIRECTIVES = ('@Translator Switch', '@Translator List', '@Translator Image List')
DATA_TYPES = {'RAW': 'RAW', 'SR': 'SR', 'MPPS': 'MPPS', 'MWL': 'MWL'}


def data_type(message_type):
    """DICOM-RAW / DICOM-SR style message types -> translator_configuration data type, else None."""
    suffix = (message_type or '').upper().rsplit('-', 1)[-1]
    return DATA_TYPES.get(suffix)


def _same(a, b):
    return bool(a) and bool(b) and str(a).strip().lower() == str(b).strip().lower()


def _code(catalog, key):
    translator = catalog.translators.get(key)
    return translator['CODE'] if translator else None


def directives(catalog, translator_key):
    """Translator Switch / List / Image List rules that can redirect or add translators at runtime."""
    if translator_key is None:
        return []
    return [{'directive': m['name'], 'path': m['path'], 'formula': m['formula'], 'owner': m['owner'],
             'evidence_id': m['evidence_id']} for m in catalog.mappings(translator_key) if m['name'] in DIRECTIVES]


def candidates(catalog, model_name, modality=None, message_type=None, manufacturer=None):
    sel = getattr(catalog, 'selection', None) or {}
    mappings = [r for r in sel.get('sdm_dcm_mapping', [])
                if _same(r.get('manufacturers_model_name'), model_name) or _same(r.get('device_observer_model_name'), model_name)]
    narrowed = [r for r in mappings if _same(r.get('manufacturer'), manufacturer)]
    mappings = narrowed or mappings
    keys = sorted({r['sdm_key'] for r in mappings})
    devices = {d['ID']: d for d in sel.get('supported_device_model', [])}
    wanted = data_type(message_type)
    rows = []
    for c in sel.get('translator_configuration', []):
        if c['sdm_key'] not in keys:
            continue
        if modality and not (c['modality'] or '').upper().startswith(modality.upper()):
            continue
        for slot in ('primary', 'secondary', 'tertiary'):
            kind = c.get(f'{slot}_datatype')
            if not kind or (wanted and kind != wanted):
                continue
            device = devices.get(c['sdm_key'], {})
            rows.append({'sdm_key': c['sdm_key'], 'device': device.get('NAME'), 'device_type': device.get('DEVICE_TYPE'),
                         'modality': c['modality'], 'integration_mode_key': c['integration_mode_key'],
                         'software_versions': c['software_versions'], 'device_characteristics': c['device_characteristics'],
                         'contrast': c['contrast'], 'slot': slot, 'data_type': kind,
                         'translator_code': _code(catalog, c.get(f'{slot}_translator_key')),
                         'image_translator_code': _code(catalog, c.get(f'{slot}_image_translator_key')),
                         'screenshot_translator_code': _code(catalog, c.get('screenshot_translator_key')),
                         'comment': c['comment'], 'line': c['_line'], 'evidence': 'Configured mapping'})
    return mappings, rows


def resolve(catalog, model_name, modality=None, message_type=None, manufacturer=None, recorded=None):
    """Returns candidate configurations, a status, and whether the recorded translator agrees."""
    mappings, rows = candidates(catalog, model_name, modality, message_type, manufacturer)
    codes = sorted({r['translator_code'] for r in rows if r['translator_code']})
    if not model_name:
        status, reason = 'Unresolved', 'No manufacturer model name recorded on the message.'
    elif not mappings:
        status, reason = 'Unresolved', f'No supported device model maps to "{model_name}" in sdm_dcm_mapping (device may be a PACS or custom).'
    elif not rows:
        status, reason = 'Unresolved', 'Device is mapped but no translator_configuration row matches the modality and data type.'
    elif len(codes) == 1:
        status, reason = 'Configured', 'All matching configurations name the same translator. Which row applied (integration mode, software version) is not stored per message.'
    elif not codes:
        status, reason = 'Unresolved', 'Matching configurations define no translator for this data type.'
    else:
        status, reason = 'Unresolved', f'{len(codes)} different translators are configured; integration mode, software version and device characteristics are not stored per message.'
    agreement = None
    if recorded and codes:
        agreement = 'Recorded translator is among the configured candidates' if recorded in codes else 'Recorded translator is NOT among the configured candidates (switch directive, manual change or newer configuration)'
    return {'status': status, 'reason': reason, 'candidate_translators': codes, 'configurations': rows[:50],
            'configurations_truncated': len(rows) > 50, 'recorded_translator': recorded, 'recorded_agreement': agreement,
            'evidence': 'Configured mapping (translator_configuration.sql, thesaurus.sql)'}
