"""Ingestion outcome of a stored DICOM message, decoded from dicom_message.PROCESSING_STAGE / PROCESSING_RETURN_CODE.

Source of truth: ProcessingStage / ProcessingReturnCode in dosewatch-all/commons/contract. The columns are persisted
as enum names (@Enumerated(EnumType.STRING)). Only the five R10 states are used; the finer outcome is `category`.

Not derivable from this database alone, and therefore never produced here:
- "Configured to be rejected": no source-backed rule maps to a message that has no recorded outcome.
- "Processing record missing": needs the listener outbox (a published event with no dicom_message row).
Objects refused before they were queued (calling AET, SOP class, storage watermark) leave no row at all.
"""
from collections import Counter

ACCEPTED = 'Confirmed accepted'
DISCARDED = 'Confirmed discarded'
CONFIGURED = 'Configured to be rejected'
MISSING = 'Processing record missing'
UNKNOWN = 'Status unknown'
STATES = [ACCEPTED, DISCARDED, CONFIGURED, MISSING, UNKNOWN]

DISCARD_REASONS = {
    'IGNORED_MPPS': 'MPPS message ignored',
    'IGNORED_SERIES_NUMBER': 'Series number is configured to be ignored for this device',
    'IGNORED_DUPLICATED_DICOM_OBJECT': 'Duplicate of an already stored DICOM object',
    'IGNORED_BY_AO': 'Ignored by advanced operations',
    'IGNORED_BY_PROCESSING': 'Ignored by processing',
    'IGNORED_OVERALL_INCLUSION': 'Included in other messages (overall inclusion)',
    'IGNORED_BY_ROUTING': 'Ignored by routing (deprecated)',
}
ERROR_REASONS = {
    'ERROR_NO_AE': 'No application entity found for the sending device',
    'ERROR_TOO_MANY_AE': 'More than one application entity matches the sending device',
    'ERROR_NO_TRANSLATOR_DEFINED': 'No translator is defined for this device, modality and data type',
    'ERROR_WRONG_PACS_CONFIGURATION': 'PACS configuration does not resolve a translator',
    'ERROR_TRANSLATOR': 'The translator raised an error',
    'ERROR_ESB': 'Publication to the ESB failed',
    'ERROR_NO_OVERALL_INCLUSION': 'Series is not part of any other message',
    'ERROR_STRUCTURING_AND_DO_NOUGHT': 'Structuring and dose-only messages conflict',
    'ERROR_AMBIGUOUS_LABELING': 'Ambiguous labeling',
}
CATEGORY_BY_STAGE = {'PROCESSED': 'accepted', 'IGNORED': 'discarded', 'ERROR': 'errored', 'WAITING': 'in progress',
                     'PROCESSING': 'in progress', 'DELAYED': 'in progress', 'WORKAROUND': 'in progress'}


def humanize(code):
    return code.replace('_', ' ').lower().capitalize() if code else None


def classify(stage, return_code):
    """One of the five R10 states plus category, reason and an evidence label. Unknown input degrades to Unknown."""
    stage = (stage or '').upper() or None
    code = (return_code or '').upper() or None
    category = CATEGORY_BY_STAGE.get(stage)
    evidence = 'Verified in selected database (stored processing state)'
    if category == 'accepted':
        return {'state': ACCEPTED, 'category': category, 'reason': humanize(code) or 'Processed',
                'evidence': evidence, 'return_code': code}
    if category == 'discarded':
        return {'state': DISCARDED, 'category': category, 'reason': DISCARD_REASONS.get(code, humanize(code)),
                'evidence': evidence, 'return_code': code}
    if category == 'errored':
        return {'state': UNKNOWN, 'category': category, 'reason': ERROR_REASONS.get(code, humanize(code)),
                'detail': 'Processing failed; the object is retained, so this is not a discard.', 'evidence': evidence, 'return_code': code}
    if category == 'in progress':
        return {'state': UNKNOWN, 'category': category, 'reason': humanize(code) or humanize(stage),
                'detail': 'Processing has not reached a final outcome.', 'evidence': evidence, 'return_code': code}
    return {'state': UNKNOWN, 'category': 'unclassified', 'reason': 'No recognised processing state is recorded.',
            'detail': 'A missing or unrecognised state is never treated as discarded or accepted.',
            'evidence': 'Not available', 'return_code': code}


def summarize(rows):
    """rows: dicts with STAGE, RETURN_CODE and MESSAGES counts -> counts per R10 state and per reason."""
    states, reasons = Counter(), Counter()
    total = 0
    for row in rows:
        c = classify(row.get('PROCESSING_STAGE') or row.get('stage'), row.get('PROCESSING_RETURN_CODE') or row.get('return_code'))
        n = int(row.get('MESSAGES') or row.get('messages') or 0)
        states[c['state']] += n
        reasons[(c['state'], c['category'], c['reason'])] += n
        total += n
    return {'total_messages': total,
            'states': {s: states.get(s, 0) for s in STATES},
            'not_derivable': {CONFIGURED: 'No source-backed rule identifies messages configured to be rejected without a recorded outcome.',
                              MISSING: 'Needs the listener outbox; not connected.'},
            'reasons': [{'state': s, 'category': cat, 'reason': r, 'messages': n}
                        for (s, cat, r), n in sorted(reasons.items(), key=lambda kv: (-kv[1], kv[0]))],
            'limits': ['Objects refused before they were queued (calling AET, SOP class, storage watermark) leave no row and are not counted.',
                       'Duplicate rows removed during association cleanup are no longer present.',
                       'A state is the final recorded outcome, not the history of earlier attempts.']}
