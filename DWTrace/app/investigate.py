"""Guided investigation on top of the study trace: findings, why-missing diagnosis, comparison, tag impact and exports.

Everything here is a pure function of a trace result (or the catalog), so it can be tested without a database. Statements always
keep the evidence boundary: Configured, Stored, Observed at runtime, or Unknown.
"""
import csv
import html
import io
import re
from collections import Counter, defaultdict
from app import ingestion
from app.trace import normalize

SEVERITY_ORDER = {'attention': 0, 'info': 1, 'ok': 2}
STATUS_UNMAPPED = 'Present in payload; no rule or source reference found'


# ---------------------------------------------------------------------------------------------------- findings
def findings(result):
    """Short prioritized list: what to look at first, why, and what to do next. Attention items come first."""
    out = []

    def add(severity, area, title, detail, next_step=None):
        out.append({'severity': severity, 'area': area, 'title': title, 'detail': detail, 'next_step': next_step})

    messages = result.get('messages', [])
    states = Counter(m.get('ingestion', {}).get('state') for m in messages)
    categories = Counter(m.get('ingestion', {}).get('category') for m in messages)
    discarded = [m for m in messages if m.get('ingestion', {}).get('state') == ingestion.DISCARDED]
    if discarded:
        reasons = sorted({m['ingestion']['reason'] for m in discarded if m['ingestion'].get('reason')})
        add('attention', 'Ingestion', f'{len(discarded)} of {len(messages)} messages were discarded',
            'Reasons: ' + '; '.join(reasons) + '.', 'Open the messages table and check the stored return code of each discarded message.')
    if categories.get('errored'):
        reasons = sorted({m['ingestion']['reason'] for m in messages if m.get('ingestion', {}).get('category') == 'errored' and m['ingestion'].get('reason')})
        add('attention', 'Ingestion', f"{categories['errored']} message(s) ended in an error",
            'Reasons: ' + '; '.join(reasons) + '. The objects are retained; they were not discarded.',
            'Fix the cause (device, translator or configuration) and reprocess.')
    if categories.get('in progress'):
        add('info', 'Ingestion', f"{categories['in progress']} message(s) have no final outcome yet", 'Processing is waiting, running or delayed.',
            'Check again later; if it stays, look at the stage and return code.')
    if categories.get('unclassified'):
        add('info', 'Ingestion', f"{categories['unclassified']} message(s) have no recognised processing state",
            'A missing or new state is never treated as accepted or discarded.', 'Check whether the stored state is a newer value than DWTrace knows.')

    unresolved = [m for m in messages if m.get('selection', {}).get('status') == 'Unresolved' and m.get('selection', {}).get('candidate_translators')]
    mismatched = [m for m in messages if 'NOT among' in str(m.get('selection', {}).get('recorded_agreement'))]
    if mismatched:
        add('attention', 'Translator', f'{len(mismatched)} message(s) used a translator that is not among the configured candidates',
            'Likely a translator switch directive, a manual change or a newer configuration than the local dictionary.',
            'Compare the deployed configuration with the local dictionary (Configuration diff).')
    elif unresolved:
        add('info', 'Translator', f'Translator selection is ambiguous for {len(unresolved)} message(s)',
            'Several translators are configured for the device and data type; the integration mode and software version are not stored per message.',
            'Use the recorded translator; confirm with the device configuration if the result looks wrong.')
    fallback = [m for m in messages if m.get('translator_source') == 'study']
    if fallback:
        add('info', 'Translator', f"{len(fallback)} message(s) record no translator; the study's translator {fallback[0].get('translator_code')} was used",
            'Rules are matched using the translator stored on the study, so the tag-to-rule join is approximate for those messages.',
            'Confirm the translator on the study is the one that processed each message.')
    none_recorded = [m for m in messages if m.get('translator_source') == 'none']
    if none_recorded:
        add('info', 'Translator', f'{len(none_recorded)} message(s) and the study record no translator',
            'No rules can be matched to the stored tags.', 'Check the device configuration and the processing state.')
    missing_translator = [m for m in messages if m.get('translator_code') and not m.get('translator_resolved')]
    if missing_translator:
        codes = ', '.join(sorted({m['translator_code'] for m in missing_translator})[:3])
        add('attention', 'Translator', f'{len(missing_translator)} message(s) use translator {codes}, which is not in the local dictionary',
            'Rules cannot be applied in this view. The local dictionary may be an older or different version than the deployed one.',
            'Refresh the Dictionaries checkout or run the configuration diff.')

    absent = result.get('expected_but_absent', [])
    if absent:
        names = ', '.join(e['field'] for e in absent[:4]) + (' …' if len(absent) > 4 else '')
        add('info', 'Tags', f'{len(absent)} configured rule(s) have no matching tag in the retained payloads', 'Examples: ' + names + '.',
            'Ask "why is it missing" for one of them; remember removed tags cannot be recovered from the retained payload.')

    runtime = result.get('runtime', {})
    if runtime.get('status') == 'Observed':
        read_absent = runtime.get('attempted_not_in_payload', [])
        if read_absent:
            add('attention', 'Runtime', f'{len(read_absent)} tag(s) were read at runtime but are not in the retained payloads',
                'The read returned empty: ' + ', '.join(e.get('tag_path') or e['key'] for e in read_absent[:4]) + '.',
                'Check what the sender delivered and whether the tag was removed before storage.')
    else:
        add('info', 'Runtime', 'No runtime events for this study', runtime.get('reason') or 'The agent is not attached.',
            'Attach the DWTrace agent (Setup check) to see which tags are actually read.')

    rti = result.get('runtime_ingestion', {})
    for e in rti.get('events', []) if rti.get('status') == 'Observed' else []:
        decision, reason = e.get('decision'), e.get('reason')
        counts = e.get('counts') or {}
        if decision == 'rejected':
            add('attention', 'Ingestion', f'An object was refused ({reason})', 'Recorded by the listener; no database row exists for it.',
                'Free storage or review the watermark configuration.')
        elif decision == 'filtered_out':
            add('attention', 'Ingestion', 'An association was fully filtered out', f"Expected {counts.get('expected', '?')} objects, none stored.",
                'Check the filtering rules for this device.')
        elif decision == 'duplicates_removed':
            add('info', 'Ingestion', f"{counts.get('removed', '?')} duplicate image(s) were removed", 'The deleted rows are no longer in the database.',
                None)
        elif decision == 'deferred':
            add('info', 'Ingestion', f'Processing was deferred ({reason})', f"Redelivery {e.get('redelivery', 0)}.", 'Check whether the study completed later.')
        elif decision == 'created' and counts.get('missing'):
            add('attention', 'Ingestion', f"The message was created with {counts['missing']} image(s) missing",
                f"Expected {counts.get('expected', '?')}, stored {counts.get('stored', '?')}.", 'Check the sender for incomplete delivery.')
        elif decision == 'pixel_data_dropped':
            add('info', 'Storage', 'Pixel data was dropped for low disk space', 'Metadata was kept.', None)

    unmapped = [t for t in result.get('tags', []) if t.get('status') == STATUS_UNMAPPED]
    if unmapped:
        add('info', 'Tags', f'{len(unmapped)} stored tag(s) have no rule or source reference',
            'Present in the payload but not mapped. Presence does not make a tag an input.', None)
    if result.get('truncated'):
        add('info', 'Coverage', f"Only {result.get('messages_inspected')} of {result.get('messages_total')} messages were inspected",
            'The limit keeps the trace fast.', 'Inspect a specific message in the Stored DICOM tags tab.')
    if not messages:
        add('info', 'Coverage', 'No DICOM messages are stored for this study', 'There is nothing to trace: the study row exists but no stored message payload was found.',
            'Check whether the study came from another source (for example MPPS only) or whether the payloads were removed.')
        return sorted(out, key=lambda f: SEVERITY_ORDER[f['severity']])
    if not any(f['severity'] == 'attention' for f in out):
        add('ok', 'Summary', 'No issues found in the evidence available',
            f"{len(messages)} message(s), {len(result.get('tags', []))} stored tags. Unknown is not the same as fine: see the Runtime section.", None)
    return sorted(out, key=lambda f: SEVERITY_ORDER[f['severity']])


# ---------------------------------------------------------------------------------------------------- why-missing
def parse_query(q):
    """('tag', 'GGGGEEEE') for (0020,0011) / 00200011 / 0020 0011, else ('text', lowercase)."""
    q = (q or '').strip()
    if re.fullmatch(r'\(?\s*[0-9a-fA-F]{4}\s*,?\s*[0-9a-fA-F]{4}\s*\)?', q):
        return 'tag', re.sub(r'[^0-9a-fA-F]', '', q).upper()
    return 'text', q.lower()


def _matches(kind, needle, key, names):
    if kind == 'tag':
        return key == needle or key.endswith('/' + needle)
    return bool(needle) and (needle in key.lower() or any(needle in (n or '').lower() for n in names))


def why(result, query):
    """Step-by-step diagnosis for one tag or field: rule, payload, runtime read, calculations, storage, and a conclusion."""
    kind, needle = parse_query(query)
    entries = {}

    def entry(key):
        return entries.setdefault(key, {'key': key, 'names': set(), 'rules': [], 'in_payload': None, 'runtime': None, 'computations': [],
                                        'storage': [], 'attribute': None})

    for t in result.get('tags', []):
        names = [r['field'] for r in t.get('rules', [])] + [t.get('name')]
        if _matches(kind, needle, t['key'], names):
            e = entry(t['key'])
            e['in_payload'] = True
            e['attribute'] = t.get('name')
            e['names'].update(n for n in names if n)
            e['rules'] = [f"{r['field']} ({r['role']})" for r in t.get('rules', [])]
            e['runtime'] = t.get('runtime')
            e['computations'] = t.get('computations', [])
            e['storage'] = t.get('storage', [])
    for a in result.get('expected_but_absent', []):
        key = normalize(a['path'])
        if _matches(kind, needle, key, [a['field']]):
            e = entry(key)
            if e['in_payload'] is None:
                e['in_payload'] = False
            e['names'].add(a['field'])
            e['rules'].append(f"{a['field']} (extracted)")
    runtime = result.get('runtime', {})
    for r in runtime.get('attempted_not_in_payload', []):
        key = r.get('key') or normalize(r.get('tag_path'))
        if _matches(kind, needle, key, r.get('elements', [])):
            e = entry(key)
            if e['in_payload'] is None:
                e['in_payload'] = False
            e['names'].update(r.get('elements', []))
            e['runtime'] = dict(r, label='Observed at runtime')
    if kind == 'text':  # an exact name beats loose substring matches
        exact = {k: e for k, e in entries.items() if needle in {n.lower() for n in e['names']}}
        entries = exact or entries
    matches = []
    for e in entries.values():
        matches.append(_diagnose(e, runtime))
    if not matches:
        return {'query': query, 'matches': [], 'conclusion': 'No rule, stored tag or runtime read matches this query in the inspected messages.',
                'next_step': 'Check the spelling or tag, whether the study has more messages than were inspected, or search the dictionary in Tag usage.'}
    return {'query': query, 'matches': sorted(matches, key=lambda m: m['path']), 'conclusion': matches[0]['conclusion'] if len(matches) == 1
            else f'{len(matches)} matches; each is diagnosed below.', 'next_step': None}


def _diagnose(e, runtime):
    rule = bool(e['rules'])
    present = e['in_payload']
    rt = e['runtime'] or {}
    observed = rt.get('label') == 'Observed at runtime'
    traced_but_unread = rt.get('label') == 'No read event recorded'
    unknown_runtime = not observed and not traced_but_unread
    steps = [
        {'question': 'Does a translator rule read it?', 'answer': 'Yes' if rule else 'No', 'evidence': 'Configured',
         'detail': ', '.join(e['rules']) if rule else 'No rule in the inspected messages\' translators references this tag.'},
        {'question': 'Is the tag in the retained payload?', 'answer': 'Yes' if present else 'No', 'evidence': 'Stored',
         'detail': 'Found in the stored DICOM.' if present else 'Not found in the retained payloads. Removed tags cannot be recovered from the retained payload.'},
        {'question': 'Did the running code read it?',
         'answer': ('Yes, ' + ('found' if rt.get('found') else 'empty')) if observed else ('No read recorded' if traced_but_unread else 'Unknown'),
         'evidence': 'Observed at runtime' if observed or traced_but_unread else 'Unknown',
         'detail': (f"{rt.get('reads')} read(s): {rt.get('found')} found, {rt.get('empty')} empty." if observed
                    else rt.get('detail') or runtime.get('reason') or 'No runtime events.')},
        {'question': 'Do calculations reference it?', 'answer': 'Yes' if e['computations'] else 'No', 'evidence': 'Configured',
         'detail': ', '.join(e['computations']) if e['computations'] else 'No calculation family references it.'},
        {'question': 'Where does it land?', 'answer': 'Declared' if e['storage'] else 'Not declared', 'evidence': 'Configured',
         'detail': ', '.join(e['storage']) if e['storage'] else 'No table column declared for it.'},
    ]
    if rule and present is False:
        conclusion = 'A rule expects this tag but it is not in the retained payload, so the extracted field would be empty.'
        if observed and not rt.get('found'):
            conclusion += ' The agent confirms the read returned empty.'
        next_step = 'Check what the sender delivered, whether another translator should apply, or whether the tag was removed before storage.'
    elif rule and present and observed and rt.get('found'):
        conclusion, next_step = 'Read as configured: the rule, the payload and the runtime read agree.', None
    elif rule and present and observed:
        conclusion = 'Configured and present, but the read returned empty. The rule may use a reference or control element that did not match.'
        next_step = 'Open the rule and check its reference, control and path scope.'
    elif rule and present and traced_but_unread:
        conclusion = 'Configured and present, but no read was recorded although the study was traced.'
        next_step = 'Check whether a control element or formula condition skipped it.'
    elif rule and present:
        conclusion = 'Configured and present. Whether it was read cannot be confirmed because there are no runtime events.'
        next_step = 'Attach the agent and reprocess to observe reads.'
    elif present and not rule and e['computations']:
        conclusion = 'Present, no translator rule maps it, but calculation source code references it directly.'
        next_step = 'Confirm in the algorithm explorer whether that reference is a real input.'
    elif present:
        conclusion = 'Present in the payload but nothing maps or references it: not an input.'
        next_step = None
    elif observed:
        conclusion = 'Read at runtime but absent from the payload and not matched by a rule in the inspected translators.'
        next_step = 'The read may come from a different translator than the one recorded on the message.'
    else:
        conclusion, next_step = 'No evidence for this tag.', None
    return {'path': e['key'], 'attribute': e.get('attribute'), 'names': sorted(e['names']), 'steps': steps, 'conclusion': conclusion,
            'next_step': next_step, 'unknown_runtime': unknown_runtime}


# ---------------------------------------------------------------------------------------------------- compare
def _meta(result, label):
    return {'label': label, 'study_id': result.get('study_id'), 'messages': len(result.get('messages', [])),
            'translators': sorted({m.get('translator_code') for m in result.get('messages', []) if m.get('translator_code')}),
            'ingestion': result.get('ingestion', {}).get('states', {}), 'tags': len(result.get('tags', [])),
            'attention': len([f for f in findings(result) if f['severity'] == 'attention']), 'runtime': result.get('runtime', {}).get('status')}


def compare(a, b, label_a='A', label_b='B'):
    """Differences that usually explain why one study worked and another did not."""
    tags_a = {t['key']: t for t in a.get('tags', [])}
    tags_b = {t['key']: t for t in b.get('tags', [])}

    def brief(t):
        return {'key': t['key'], 'name': t.get('name'), 'rules': [r['field'] for r in t.get('rules', [])]}

    only_a = [brief(tags_a[k]) for k in sorted(set(tags_a) - set(tags_b))]
    only_b = [brief(tags_b[k]) for k in sorted(set(tags_b) - set(tags_a))]
    rule_diff, runtime_diff = [], []
    for k in sorted(set(tags_a) & set(tags_b)):
        ra = sorted({r['field'] for r in tags_a[k].get('rules', [])})
        rb = sorted({r['field'] for r in tags_b[k].get('rules', [])})
        if ra != rb:
            rule_diff.append({'key': k, 'name': tags_a[k].get('name'), label_a: ra, label_b: rb})
        la = (tags_a[k].get('runtime') or {}).get('label')
        lb = (tags_b[k].get('runtime') or {}).get('label')
        if la != lb:
            runtime_diff.append({'key': k, 'name': tags_a[k].get('name'), label_a: la, label_b: lb})
    abs_a = {e['field'] for e in a.get('expected_but_absent', [])}
    abs_b = {e['field'] for e in b.get('expected_but_absent', [])}
    ma, mb = _meta(a, label_a), _meta(b, label_b)
    summary = []
    if ma['translators'] != mb['translators']:
        summary.append(f"Different translators: {label_a} used {', '.join(ma['translators']) or 'none recorded'}; {label_b} used {', '.join(mb['translators']) or 'none recorded'}.")
    if ma['ingestion'] != mb['ingestion']:
        summary.append('Ingestion outcomes differ: ' + f"{label_a} {_nonzero(ma['ingestion'])}; {label_b} {_nonzero(mb['ingestion'])}.")
    if only_a or only_b:
        summary.append(f'{len(only_a)} tag(s) only in {label_a}, {len(only_b)} only in {label_b}.')
    if abs_a != abs_b:
        summary.append(f"Configured rules absent from the payload differ: {len(abs_a - abs_b)} only for {label_a}, {len(abs_b - abs_a)} only for {label_b}.")
    if rule_diff:
        summary.append(f'{len(rule_diff)} shared tag(s) are handled by different rules.')
    if runtime_diff:
        summary.append(f'{len(runtime_diff)} shared tag(s) have different runtime evidence.')
    if not summary:
        summary.append('No differences found in translators, ingestion outcomes, tags, rules or runtime evidence.')
    return {'a': ma, 'b': mb, 'only_a': only_a, 'only_b': only_b, 'rule_differences': rule_diff, 'runtime_differences': runtime_diff,
            'absent_only_a': sorted(abs_a - abs_b), 'absent_only_b': sorted(abs_b - abs_a), 'summary': summary}


def _nonzero(states):
    parts = [f'{n} {k.lower()}' for k, n in states.items() if n]
    return ', '.join(parts) or 'none'


# ---------------------------------------------------------------------------------------------------- tag impact
def descendants(catalog, owner_code, element_name):
    """Translators that inherit the rule `element_name` owned by `owner_code` (children that override it are excluded)."""
    owner = catalog.find(owner_code)
    if owner is None:
        return []
    affected = []
    for t in catalog.translators.values():
        chain = catalog.chain(t['ID'])
        ids = [c['ID'] for c in chain]
        if owner['ID'] not in ids:
            continue
        before = ids[:ids.index(owner['ID'])]
        if any(row['ELEMENT_NAME'] == element_name for tid in before for row in catalog.by_translator[tid]):
            continue  # a child defines its own element with this name
        affected.append(t)
    return affected


def impact(catalog, lineage, logs, events, query, limit=100):
    """Dictionary-wide reach of a tag or field: translators, fields, calculations, storage columns, log statements, runtime reads."""
    kind, needle = parse_query(query)
    rows = []
    for r in lineage.rows:
        if not isinstance(r['id'], int):
            continue
        key = normalize(r.get('path'))
        if _matches(kind, needle, key, [r.get('name'), r.get('owner')]):
            rows.append(r)
    affected, seen = {}, set()
    for r in rows[:2000]:
        for t in descendants(catalog, r['owner'], r['name']):
            if t['ID'] not in seen:
                seen.add(t['ID'])
                affected[t['ID']] = t
    modalities = Counter((t.get('MODALITY') or 'Unspecified') for t in affected.values())
    vendors = Counter((t.get('CONSTRUCTOR') or 'Generic') for t in affected.values())
    fields = sorted({r['name'] for r in rows})
    key = needle if kind == 'tag' else ''
    runtime = events.tag_usage(key) if (events is not None and key) else None
    return {'query': query, 'kind': kind, 'rules': len(rows), 'fields': fields[:100],
            'owners': sorted({r['owner'] for r in rows})[:limit],
            'affected_translators': len(affected),
            'translators': [{'code': t['CODE'], 'modality': t.get('MODALITY'), 'manufacturer': t.get('CONSTRUCTOR'), 'model': t.get('MODEL')}
                            for t in sorted(affected.values(), key=lambda t: t['CODE'])[:limit]],
            'by_modality': dict(modalities.most_common()), 'by_vendor': dict(vendors.most_common(15)),
            'algorithms': sorted({c['label'] for r in rows for c in r.get('computations', [])}),
            'storage': sorted({f"{b['table']}.{b['column']}" for r in rows for b in r.get('storage', [])}),
            'log_statements': logs.for_fields(fields[:10], key, limit=10) if logs is not None else [],
            'runtime': runtime,
            'evidence': {'rules': 'Configured (dictionary)', 'algorithms': 'Direct source dependency or candidate match',
                         'storage': 'Declared storage mapping', 'runtime': 'Observed at runtime' if runtime else 'Unknown: no runtime events for this tag'},
            'note': 'Reach is configured, not usage: a translator listed here is configured to read the tag, not proven to have done so.'}


# ---------------------------------------------------------------------------------------------------- exports
CSV_COLUMNS = ['tag_path', 'attribute', 'vr', 'messages', 'rules', 'computations', 'declared_storage', 'runtime', 'runtime_reads', 'evidence']


def to_csv(result):
    def safe(v):  # spreadsheet formula injection guard
        v = '' if v is None else str(v)
        return "'" + v if v.startswith(('=', '+', '-', '@')) else v
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(CSV_COLUMNS)
    for t in result.get('tags', []):
        rt = t.get('runtime') or {}
        writer.writerow([safe(x) for x in [t['key'], t.get('name'), t.get('vr'), len(t.get('messages', [])),
                                           '; '.join(f"{r['field']} ({r['role']})" for r in t.get('rules', [])), '; '.join(t.get('computations', [])),
                                           '; '.join(t.get('storage', [])), rt.get('label'), rt.get('reads'), t.get('status')]])
    return '\ufeff' + out.getvalue()


def _customer(audience):
    return audience == 'customer'


def to_markdown(result, audience='technical', title=None):
    customer = _customer(audience)
    lines = [f"# {title or 'DWTrace study investigation'}", '']
    lines.append('Customer view: identifiers, formulas and log lines are omitted.' if customer else f"Study {result.get('study_id')}")
    if result.get('demo'):
        lines.append('**Demo data: synthetic, not a real study.**')
    lines += ['', '## What to look at first', '']
    for f in result.get('findings') or findings(result):
        lines.append(f"- **{f['severity'].title()} · {f['area']}**: {f['title']}. {f['detail']}" + (f" Next: {f['next_step']}" if f.get('next_step') else ''))
    lines += ['', '## Ingestion outcome', '']
    for state, n in result.get('ingestion', {}).get('states', {}).items():
        lines.append(f'- {state}: {n}')
    lines += ['', '## Tags', '', '| Tag | Attribute | Rules | Runtime | Evidence |', '| --- | --- | --- | --- | --- |']
    for t in result.get('tags', [])[:200]:
        rules = ', '.join(f"{r['field']} ({r['role']})" for r in t.get('rules', [])) or '—'
        lines.append(f"| {t['key']} | {_md(t.get('name'))} | {_md(rules)} | {(t.get('runtime') or {}).get('label', '—')} | {_md(t.get('status'))} |")
    if result.get('expected_but_absent'):
        lines += ['', '## Configured rules whose tag was not found', '']
        lines += [f"- {_md(e['field'])} ({e['path']})" for e in result['expected_but_absent'][:100]]
    lines += ['', '## Limits', ''] + [f'- {l}' for l in result.get('limitations', [])]
    return '\n'.join(lines) + '\n'


def _md(value):
    return str(value if value is not None else '—').replace('|', '\\|').replace('\n', ' ')


def to_html(result, audience='technical', title=None):
    customer = _customer(audience)
    e = html.escape
    rows = []
    for t in result.get('tags', []):
        rules = ', '.join(f"{r['field']} ({r['role']})" for r in t.get('rules', [])) or '—'
        rt = t.get('runtime') or {}
        rows.append(f"<tr><td><code>{e(t['key'])}</code></td><td>{e(str(t.get('name') or ''))}</td><td>{e(rules)}</td>"
                    f"<td>{e(', '.join(t.get('computations', [])) or '—')}</td><td>{e(', '.join(t.get('storage', [])) or '—')}</td>"
                    f"<td>{e(str(rt.get('label') or '—'))}</td><td>{e(str(t.get('status') or ''))}</td></tr>")
    cards = ''.join(f"<div class='f {e(f['severity'])}'><b>{e(f['area'])}</b> {e(f['title'])}<br><span>{e(f['detail'])}</span>"
                    + (f"<br><i>Next: {e(f['next_step'])}</i>" if f.get('next_step') else '') + '</div>' for f in (result.get('findings') or findings(result)))
    states = ''.join(f"<div class='s'><b>{n}</b>{e(k)}</div>" for k, n in result.get('ingestion', {}).get('states', {}).items())
    who = 'Selected study' if customer else f"Study {e(str(result.get('study_id')))}"
    demo = "<p class='demo'>Demo data: synthetic, not a real study.</p>" if result.get('demo') else ''
    limits = ''.join(f'<li>{e(l)}</li>' for l in result.get('limitations', []))
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><title>{e(title or 'DWTrace study investigation')}</title>
<style>body{{font-family:"Source Sans Pro",Calibri,Arial,sans-serif;margin:32px;color:#000}}h1,h2{{margin:0 0 10px}}h2{{margin-top:28px}}
.f,.s{{border-radius:10px;padding:12px 14px;margin:8px 0;background:#E4E4E4}}.f.attention{{background:#F37F63}}.f.ok{{background:#19BB7C}}
.s{{display:inline-block;margin-right:10px;min-width:150px}}.s b{{display:block;font-size:28px;color:#6022A6}}table{{border-collapse:collapse;width:100%}}
td,th{{border-bottom:1px solid #E4E4E4;padding:6px 8px;text-align:left;vertical-align:top;font-size:14px}}.demo{{background:#F8D754;padding:8px 12px;border-radius:8px}}
code{{font-size:13px}}@media print{{body{{margin:12px}}}}</style></head><body>
<h1>{e(title or 'DWTrace study investigation')}</h1><p>{who} · {e(result.get('evidence_level', ''))}</p>{demo}
<h2>What to look at first</h2>{cards}<h2>Ingestion outcome</h2>{states}
<h2>Tags</h2><table><thead><tr><th>Tag</th><th>Attribute</th><th>Rules</th><th>Calculations</th><th>Declared storage</th><th>Runtime</th><th>Evidence</th></tr></thead><tbody>{''.join(rows)}</tbody></table>
<h2>Limits</h2><ul>{limits}</ul></body></html>"""
