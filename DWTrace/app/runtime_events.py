"""Reader for tag-consumption events written by the DoseWatch translator (TagTraceRecorder, JSON lines).

Events are metadata only (element, tag path, outcome, count); study and SOP UIDs are salted hashes unless the
installation turned raw identifiers on. The reader tolerates partial/corrupt lines, duplicate deliveries (same
event_id) and out-of-order timestamps. Absence of events is *Unknown* unless tracing demonstrably covered the study.
"""
import hashlib
import json
import re
from collections import defaultdict
from pathlib import Path
from threading import Lock

PATTERNS = ('tag-trace-*.jsonl', 'ingestion-trace-*.jsonl')
MAX_BYTES = 256 * 1024 * 1024


def study_ref(uid, salt=''):
    """Same derivation as TagTraceRecorder.identifier: first 8 bytes of SHA-256(salt + uid), hex."""
    return hashlib.sha256((salt + uid).encode('utf-8')).hexdigest()[:16] if uid else None


def normalize(path):
    return re.sub(r'\[\d+\]|\{\d+\}', '', path or '').upper()


class RuntimeEvents:
    def __init__(self, directory='', salt=''):
        self.directory = Path(directory) if directory else None
        self.salt = salt
        self._lock = Lock()
        self._signature = None
        self._reset()

    def _reset(self):
        self.by_study = defaultdict(list)
        self.ingestion_by_study = defaultdict(list)
        self.system_ingestion = []
        self.seen = set()
        self.seen_keys = set()
        self.files = self.events = self.duplicates = self.bad_lines = self.skipped_files = 0
        self.ingestion_events = self.ingestion_repeats = 0
        self.first_ts = self.last_ts = None

    def configured(self):
        return self.directory is not None

    def _files(self):
        if not self.directory or not self.directory.is_dir():
            return []
        return sorted(f for pattern in PATTERNS for f in self.directory.glob(pattern))

    def refresh(self):
        """Reload only when a file was added or grew; a rolled-over or rewritten file triggers a full rebuild."""
        with self._lock:
            files = self._files()
            signature = tuple((f.name, f.stat().st_size, f.stat().st_mtime_ns) for f in files)
            if signature == self._signature:
                return
            self._reset()
            self._signature = signature
            for path in files:
                if path.stat().st_size > MAX_BYTES:
                    self.skipped_files += 1
                    continue
                self.files += 1
                with path.open('r', encoding='utf-8', errors='replace') as handle:
                    for line in handle:
                        self._ingest(line)

    def _ingest(self, line):
        line = line.strip()
        if not line:
            return
        try:
            event = json.loads(line)
        except ValueError:
            self.bad_lines += 1  # partial write at the tail of a live file, or corruption
            return
        if isinstance(event, dict) and event.get('type') == 'health':
            return
        if isinstance(event, dict) and event.get('type') == 'ingestion':
            self._ingest_ingestion(event)
            return
        if not isinstance(event, dict) or not event.get('event_id') or not event.get('element'):
            self.bad_lines += 1
            return
        if event['event_id'] in self.seen:
            self.duplicates += 1
            return
        self.seen.add(event['event_id'])
        self.events += 1
        ts = event.get('ts')
        if ts:
            self.first_ts = ts if self.first_ts is None or ts < self.first_ts else self.first_ts
            self.last_ts = ts if self.last_ts is None or ts > self.last_ts else self.last_ts
        self.by_study[event.get('study_ref')].append(event)

    def _ingest_ingestion(self, event):
        key = event.get('natural_key') or event.get('event_id')
        if not key or not event.get('decision'):
            self.bad_lines += 1
            return
        if key in self.seen_keys:  # JMS redelivery or a duplicated delivery of the same decision
            self.ingestion_repeats += 1
            return
        self.seen_keys.add(key)
        self.ingestion_events += 1
        ts = event.get('ts')
        if ts:
            self.first_ts = ts if self.first_ts is None or ts < self.first_ts else self.first_ts
            self.last_ts = ts if self.last_ts is None or ts > self.last_ts else self.last_ts
        if event.get('study_ref'):
            self.ingestion_by_study[event['study_ref']].append(event)
        else:
            self.system_ingestion.append(event)

    def coverage(self):
        self.refresh()
        if not self.configured():
            return {'configured': False, 'status': 'Unknown',
                    'detail': 'Runtime tracing is not connected. Attach the DWTrace agent (see GET /api/agent/setup).'}
        listener = defaultdict(int)
        for e in self.system_ingestion:
            listener[f"{e.get('component')}: {e.get('decision')} ({e.get('reason')})"] += 1
        return {'configured': True, 'directory_exists': self.directory.is_dir(), 'files': self.files, 'events': self.events,
                'ingestion_events': self.ingestion_events, 'ingestion_repeats_ignored': self.ingestion_repeats,
                'ingestion_studies': len(self.ingestion_by_study), 'system_level_ingestion': dict(listener),
                'studies': len([k for k in self.by_study if k]), 'duplicates_ignored': self.duplicates,
                'unreadable_lines': self.bad_lines, 'skipped_oversize_files': self.skipped_files,
                'first_event': self.first_ts, 'last_event': self.last_ts,
                'status': 'Collecting' if (self.events or self.ingestion_events) else 'No events found',
                'detail': 'Counts only first resolutions per message; cache hits and early-return reads are not events. '
                          'Studies processed while tracing was off have no events and remain Unknown.'}

    def for_study(self, study_uid):
        """Events for a study, matched by salted hash, or by raw UID when the installation wrote raw identifiers."""
        self.refresh()
        if not study_uid:
            return []
        return self.by_study.get(study_ref(study_uid, self.salt), []) + self.by_study.get(study_uid, [])

    def tag_usage(self, tag_key):
        """Runtime reads of one tag path across every traced study: how many studies, reads, found and empty. None without events."""
        self.refresh()
        key = normalize(tag_key)
        studies, reads, found, empty, elements = set(), 0, 0, 0, set()
        for study, events in self.by_study.items():
            for e in events:
                path = normalize(e.get('tag_path'))
                if path == key or path.endswith('/' + key):
                    studies.add(study)
                    reads += 1
                    found += int(e.get('outcome') == 'found')
                    empty += int(e.get('outcome') == 'empty')
                    elements.add(e.get('element'))
        if not reads:
            return None
        return {'studies': len(studies), 'reads': reads, 'found': found, 'empty': empty, 'elements': sorted(x for x in elements if x),
                'window': [self.first_ts, self.last_ts]}

    def ingestion_for_study(self, study_uid):
        """Observed ingestion decisions for a study (refusals, filtering, duplicate removal, deferrals, creation, skips)."""
        self.refresh()
        if not self.configured():
            return {'status': 'Unknown', 'reason': 'Runtime tracing is not connected. Attach the DWTrace agent (see GET /api/agent/setup).', 'events': []}
        if not study_uid:
            return {'status': 'Unknown', 'reason': 'The study has no Study Instance UID.', 'events': []}
        events = self.ingestion_by_study.get(study_ref(study_uid, self.salt), []) + self.ingestion_by_study.get(study_uid, [])
        if not events:
            return {'status': 'Unknown', 'reason': 'No ingestion events for this study: the agent may not be attached, tracing may have been off, or nothing was decided '
                    'at the traced boundaries (GET /api/agent/setup).', 'events': []}
        ordered = sorted(events, key=lambda e: e.get('ts') or '')
        by_decision = defaultdict(int)
        for e in ordered:
            by_decision[f"{e.get('decision')} ({e.get('reason')})"] += 1
        return {'status': 'Observed', 'reason': '', 'events': ordered, 'by_decision': dict(by_decision)}

    def study_summary(self, study_uid):
        """Per tag path: reads, outcomes, elements and translators. None-ish status when the study has no events."""
        events = self.for_study(study_uid)
        if not self.configured():
            return {'status': 'Unknown', 'reason': 'Runtime tracing is not connected. Attach the DWTrace agent (see GET /api/agent/setup).', 'tags': {}, 'events': 0}
        if not events:
            return {'status': 'Unknown', 'reason': 'No runtime events for this study: the agent may not be attached, tracing may have been off, or the study was processed before tracing started (GET /api/agent/setup).',
                    'tags': {}, 'events': 0}
        tags = {}
        for e in events:
            key = normalize(e.get('tag_path')) or 'formula:' + e['element']
            t = tags.setdefault(key, {'tag_path': e.get('tag_path'), 'elements': set(), 'translators': set(), 'reads': 0, 'found': 0,
                                      'empty': 0, 'sources': set(), 'first': None, 'last': None})
            t['elements'].add(e['element'])
            t['translators'].add(e.get('translator'))
            t['sources'].add(e.get('source'))
            t['reads'] += 1
            t['found'] += int(e.get('outcome') == 'found')
            t['empty'] += int(e.get('outcome') == 'empty')
            ts = e.get('ts')
            if ts:
                t['first'] = ts if t['first'] is None or ts < t['first'] else t['first']
                t['last'] = ts if t['last'] is None or ts > t['last'] else t['last']
        for t in tags.values():
            for k in ('elements', 'translators', 'sources'):
                t[k] = sorted(x for x in t[k] if x)
        return {'status': 'Observed', 'reason': '', 'tags': tags, 'events': len(events)}
