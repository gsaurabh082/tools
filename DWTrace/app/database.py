"""Bounded, parameterized reads. Each connection is in a read-only transaction."""
import hashlib
import json
import os
import ssl
from dataclasses import dataclass, field
from datetime import datetime, timezone
from threading import RLock
from contextlib import contextmanager
from contextvars import ContextVar
import pymysql
from pymysql.cursors import DictCursor
from app.config import BASE

CONNECTIONS_FILE = BASE / 'data/db_connections.json'
MAX_CONNECTIONS = 10
_connections_lock = RLock()


class DatabaseUnavailable(RuntimeError):
    pass


@dataclass(frozen=True)
class Settings:
    host: str
    port: int
    user: str
    password: str = field(repr=False)
    database: str = 'serphydose'
    ssl_mode: str = 'disabled'
    ssl_ca: str = ''


_settings = None
_settings_lock = RLock()
_request_settings = ContextVar('database_request_settings', default=None)


@contextmanager
def pinned_settings():
    """An agent's tool sequence keeps the database it started with."""
    token = _request_settings.set(current_settings())
    try:
        yield
    finally:
        _request_settings.reset(token)


def current_settings():
    if _request_settings.get() is not None:
        return _request_settings.get()
    with _settings_lock:
        return _settings or Settings(os.getenv('DWTRACE_DB_HOST', ''), int(os.getenv('DWTRACE_DB_PORT', '3306')),
                                     os.getenv('DWTRACE_DB_USER', ''), os.getenv('DWTRACE_DB_PASSWORD', ''),
                                     os.getenv('DWTRACE_DB_NAME', 'serphydose'))


def public_settings():
    s = current_settings()
    return {'host': s.host, 'port': s.port, 'user': s.user, 'database': s.database,
            'password_configured': bool(s.password), 'scope': 'This running app; changes are not written to disk.'}


def configure(host, port, user, password, database, apply=False):
    global _settings
    previous = current_settings()
    if password is None:
        password = previous.password if (host, port, user) == (previous.host, previous.port, previous.user) else ''
    candidate = Settings(host, port, user, password, database)
    with connection(candidate) as db:
        tables = rows(db, 'SELECT TABLE_NAME FROM information_schema.TABLES WHERE TABLE_SCHEMA=%s '
                         'AND LOWER(TABLE_NAME) IN (%s,%s,%s)', (database, 'study', 'serie', 'dicom_message'))
        if len(tables) != 3:
            raise DatabaseUnavailable('Connected, but this schema lacks the DoseWatch study, serie or dicom_message tables.')
    if apply:
        with _settings_lock:
            _settings = candidate
    return {'connected': True, 'applied': apply, 'mode': 'read-only', 'database': database}


def _connection_key(host, port, user, database):
    # A short hash, not "user@host:port/db" verbatim - keeps the id URL-path-safe (no "/" or ":").
    identity = f'{user}@{host}:{port}/{database}'
    return hashlib.sha1(identity.encode()).hexdigest()[:16]


def _load_connections():
    if not CONNECTIONS_FILE.exists():
        return {}
    try:
        return json.loads(CONNECTIONS_FILE.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}


def _write_connections(data):
    CONNECTIONS_FILE.parent.mkdir(parents=True, exist_ok=True)
    pending = CONNECTIONS_FILE.with_suffix('.tmp')
    pending.write_text(json.dumps(data, indent=2), encoding='utf-8')
    pending.replace(CONNECTIONS_FILE)


def list_connections():
    with _connections_lock:
        data = _load_connections()
    entries = [dict(v, name=k, password_configured=bool(v.get('password'))) for k, v in data.items()]
    for entry in entries:
        entry.pop('password', None)
    return sorted(entries, key=lambda e: e.get('last_used', ''), reverse=True)[:MAX_CONNECTIONS]


def remember_connection(host, port, user, password, database, remember_password):
    """Called after a successful Connect & use — never after a mere Test."""
    key = _connection_key(host, port, user, database)
    with _connections_lock:
        data = _load_connections()
        entry = {'host': host, 'port': port, 'user': user, 'database': database,
                 'last_used': datetime.now(timezone.utc).isoformat()}
        if remember_password and password:
            entry['password'] = password
        elif not remember_password:
            pass  # explicit opt-out: never keep a previously remembered password either
        elif data.get(key, {}).get('password'):
            entry['password'] = data[key]['password']
        data[key] = entry
        if len(data) > MAX_CONNECTIONS:
            oldest = sorted(data, key=lambda k: data[k].get('last_used', ''))[:len(data) - MAX_CONNECTIONS]
            for k in oldest:
                del data[k]
        _write_connections(data)


def get_connection(name):
    with _connections_lock:
        return _load_connections().get(name)


def delete_connection(name):
    with _connections_lock:
        data = _load_connections()
        data.pop(name, None)
        _write_connections(data)


def multi_database_overview(names):
    if not names or len(names) > MAX_CONNECTIONS or len(set(names)) != len(names):
        raise ValueError(f'Select between 1 and {MAX_CONNECTIONS} distinct saved databases.')
    saved = {name: get_connection(name) for name in names}
    results = []
    for name in names:
        item = saved[name]
        if not item:
            results.append({'name': name, 'error': 'Saved connection not found.'})
            continue
        if not item.get('password'):
            results.append({'name': name, 'error': 'Password was not saved; connect to this database and opt in to remember it first.'})
            continue
        settings = Settings(item['host'], item['port'], item['user'], item['password'], item['database'])
        try:
            with connection(settings) as db:
                count = rows(db, 'SELECT COUNT(*) AS STUDY_COUNT FROM study')[0]['STUDY_COUNT']
                modalities = rows(db, 'SELECT MODALITY, COUNT(*) AS STUDY_COUNT, '
                                      'SUM(TOTAL_EFFECTIVE_DOSE_IN_MSV) AS TOTAL_DOSE_MSV '
                                      'FROM study WHERE MODALITY IS NOT NULL GROUP BY MODALITY '
                                      'ORDER BY STUDY_COUNT DESC LIMIT 20')
            results.append({'name': name, 'database': item['database'], 'host': item['host'],
                            'study_count': count, 'modalities': modalities})
        except DatabaseUnavailable:
            results.append({'name': name, 'database': item['database'],
                            'error': 'Could not read this DoseWatch schema. Check saved connection and table access.'})
    return results


def open_connection(settings=None):
    settings = settings or current_settings()
    tls = None
    if settings.ssl_mode != 'disabled':
        if settings.ssl_mode == 'verify_identity':
            tls = ssl.create_default_context(cafile=settings.ssl_ca or None)
        else:
            tls = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
            tls.check_hostname = False
            tls.verify_mode = ssl.CERT_NONE
    # Retry one failed handshake on intermittent VPN links; never retry a query
    # or change database state. All successful connections are made read-only below.
    for attempt in range(2):
        try:
            result = pymysql.connect(host=settings.host, port=settings.port,
                                   user=settings.user, password=settings.password,
                                   database=settings.database, charset='utf8mb4',
                                   connect_timeout=5, read_timeout=15, write_timeout=5, cursorclass=DictCursor,
                                   autocommit=False, ssl=tls)
            if tls is not None and not isinstance(result._sock, ssl.SSLSocket):
                result.close()
                raise DatabaseUnavailable('The server did not negotiate required TLS.')
            return result
        except pymysql.OperationalError as exc:
            if attempt or exc.args[0] not in (2003, 2013):
                raise


@contextmanager
def connection(settings=None):
    if not (settings or current_settings()).host:
        raise DatabaseUnavailable('Database not configured. Source exploration is available.')
    db = None
    try:
        db = open_connection(settings) if settings is not None else open_connection()
        with db.cursor() as cursor:
            cursor.execute('SET SESSION TRANSACTION READ ONLY')
        yield db
    except pymysql.MySQLError as exc:
        # Driver errors can contain server, user or SQL details. Do not send them to the browser.
        raise DatabaseUnavailable(f'Database read failed (code {exc.args[0]}). Check connection and schema configuration.') from None
    finally:
        if db:
            db.rollback()
            db.close()


def rows(db, sql, params=()):
    with db.cursor() as cursor:
        cursor.execute(sql, params or None)
        return list(cursor.fetchall())


STUDY_COLUMNS = 'ID, STUDY_ID, STUDY_INSTANCE_UID, MODALITY, TRANSLATOR_CODE, IMAGE_TRANSLATOR_CODE, DT_CREATED, DT_UPDATED'


def studies(query='', kind='auto'):
    with connection() as db:
        if not query:
            return rows(db, f'SELECT {STUDY_COLUMNS} FROM study ORDER BY ID DESC LIMIT 20')
        if kind == 'auto':
            return rows(db, f'SELECT {STUDY_COLUMNS} FROM study WHERE STUDY_ID=%s OR STUDY_INSTANCE_UID=%s'
                        + (' OR ID=%s' if query.isdecimal() else '') + ' ORDER BY ID DESC LIMIT 21',
                        (query, query, query) if query.isdecimal() else (query, query))
        column = {'id': 'ID', 'study_id': 'STUDY_ID', 'uid': 'STUDY_INSTANCE_UID'}[kind]
        if kind == 'id' and not query.isdecimal():
            return []
        return rows(db, f'SELECT {STUDY_COLUMNS} FROM study WHERE {column}=%s ORDER BY ID DESC LIMIT 21', (query,))


def study_suggestions(query='', kind='auto'):
    if not query:
        return studies()
    # Prefix search escapes SQL wildcards. Numeric database IDs use exact lookup;
    # UID and DICOM Study ID support prefix matching without casting indexed IDs.
    prefix = query.replace('!', '!!').replace('%', '!%').replace('_', '!_') + '%'
    conditions, params = [], []
    if kind in ('auto', 'id') and query.isdecimal():
        conditions.append('ID=%s')
        params.append(query)
    for mode, column in [('study_id', 'STUDY_ID'), ('uid', 'STUDY_INSTANCE_UID')]:
        if kind in ('auto', mode):
            conditions.append(f"{column} LIKE %s ESCAPE '!'")
            params.append(prefix)
    if not conditions:
        return []
    with connection() as db:
        return rows(db, f'SELECT {STUDY_COLUMNS} FROM study WHERE ' + ' OR '.join(conditions)
                    + ' ORDER BY ID DESC LIMIT 20', tuple(params))


def study_snapshot(study_id):
    with connection() as db:
        found = rows(db, f'SELECT {STUDY_COLUMNS}, PATIENT_SIZE, PATIENT_WEIGHT, PATIENT_AGE, '
                         'TOTAL_EFFECTIVE_DOSE_IN_MSV, IN_PROGRESS FROM study WHERE ID=%s', (study_id,))
        if not found:
            return None
        study = found[0]
        series = rows(db, 'SELECT ID, SERIE_ID, DTYPE, SERIES_NUMBER, EFFECTIVE_DOSE_IN_MSV FROM serie WHERE STUDY_KEY=%s ORDER BY ID LIMIT 501', (study_id,))
        messages = rows(db, 'SELECT ID, MESSAGE_TYPE, TRANSLATOR_CODE, PROCESSING_STAGE, PROCESSING_RETURN_CODE, '
                            'DT_INSERTED, DT_PROCESSING_MSG, NUMBER_OF_IMAGES, MANUFACTURERS_MODEL_NAME, SERIES_NUMBER '
                            'FROM dicom_message WHERE STUDY_INSTANCE_UID=%s ORDER BY ID LIMIT 501', (study['STUDY_INSTANCE_UID'],))
        results = {}
        if study['MODALITY'] == 'CT':
            results['ct_study'] = rows(db, 'SELECT ID, CT_DOSE_LENGTH_PRODUCT_TOTAL, CTDI_VOL_MAX, DLP_SSDE, LOCALIZER_STORED FROM ct_study WHERE ID=%s', (study_id,))
            results['ct_series'] = rows(db, 'SELECT c.ID, c.PIXEL_SPACING, c.SLICE_LOCATION, c.CTDI_VOL_SSDE, c.WE_DIAMETER_TG_220, '
                                        'c.WE_DIAMETER_FROM_DEVICE, c.CTDI_VOL_SSDE_TG_220, c.CTDI_VOL_SSDE_FROM_DEVICE '
                                        'FROM ct_serie c JOIN serie s ON s.ID=c.ID WHERE s.STUDY_KEY=%s LIMIT 501', (study_id,))
            results['organ_dose'] = rows(db, 'SELECT g.ID AS GROUP_ID, g.SERIES_KEY, m.NAME AS METHOD, g.NB_ORGANS_CALCULATED, '
                                            'g.DATE_TIME_START, g.DATE_TIME_END, e.ORGAN_KEY, e.ABSORBED_DOSE_IN_MGY, e.EQUIVALENT_DOSE_IN_MSV '
                                            'FROM dose_estimate_group g JOIN serie s ON s.ID=g.SERIES_KEY '
                                            'JOIN dose_estimate_method m ON m.ID=g.DOSE_ESTIMATE_METHOD_KEY '
                                            'LEFT JOIN organ_dose_estimate e ON e.DOSE_ESTIMATE_GROUP_KEY=g.ID '
                                            'WHERE s.STUDY_KEY=%s ORDER BY g.ID, e.ID LIMIT 1001', (study_id,))
        if study['MODALITY'] == 'XA':
            results['xa_study'] = rows(db, 'SELECT ID, ENTRANCE_DOSE_IN_MGY, PEAK_SKIN_DOSE, CALIBRATION_FACTOR, '
                                        'SDM_CORRECTION_FACTOR_FLUORO, SDM_CORRECTION_FACTOR_RECORD FROM xa_study WHERE ID=%s', (study_id,))
        codes = list(dict.fromkeys([study['TRANSLATOR_CODE'], study['IMAGE_TRANSLATOR_CODE']] + [m['TRANSLATOR_CODE'] for m in messages]))
        # Deterministic primary translator: the study's own recorded translator wins; only
        # fall back to "whichever message code carried the most images" when neither is set.
        primary = study['TRANSLATOR_CODE'] or study['IMAGE_TRANSLATOR_CODE']
        if not primary and messages:
            image_counts = {}
            for m in messages:
                if m['TRANSLATOR_CODE']:
                    image_counts[m['TRANSLATOR_CODE']] = image_counts.get(m['TRANSLATOR_CODE'], 0) + (m['NUMBER_OF_IMAGES'] or 0)
            if image_counts:
                primary = max(image_counts, key=image_counts.get)
        truncated = len(series) > 500 or len(messages) > 500 or any(len(v) > (1000 if k == 'organ_dose' else 500) for k, v in results.items())
        return {'study': study, 'series': series[:500], 'messages': messages[:500],
                'results': {k: v[:1000 if k == 'organ_dose' else 500] for k, v in results.items()},
                'translator_codes': [c for c in codes if c], 'primary_translator_code': primary, 'truncated': truncated,
                'evidence_level': 'persisted snapshot',
                'limitations': ['Stored values and message states are observations, not a full execution trace.',
                               'Local dictionary rules can differ from the rules deployed when the study was processed.',
                               'No result row does not prove a calculation was skipped or failed.']}


def message_state_counts(limit=200):
    """Message counts per recorded processing stage and return code (final outcome only)."""
    with connection() as db:
        return rows(db, 'SELECT PROCESSING_STAGE, PROCESSING_RETURN_CODE, COUNT(*) AS MESSAGES FROM dicom_message '
                        'GROUP BY PROCESSING_STAGE, PROCESSING_RETURN_CODE ORDER BY MESSAGES DESC LIMIT %s', (limit,))


def modality_ranking(limit=10):
    with connection() as db:
        return rows(db, 'SELECT MODALITY, COUNT(*) AS STUDY_COUNT, SUM(TOTAL_EFFECTIVE_DOSE_IN_MSV) AS TOTAL_DOSE_MSV '
                        'FROM study WHERE MODALITY IS NOT NULL GROUP BY MODALITY ORDER BY STUDY_COUNT DESC LIMIT %s', (limit,))


# Patient names/DOB are never read here; PATIENT_ID is only selected when the caller explicitly reveals identifiers.
def _patient_label_column(reveal_identifiers):
    return 'p.PATIENT_ID' if reveal_identifiers else "CONCAT('patient-', p.ID)"


def dose_leaderboard(limit=10, reveal_identifiers=False):
    with connection() as db:
        return rows(db, f'SELECT {_patient_label_column(reveal_identifiers)} AS PATIENT_LABEL, COUNT(s.ID) AS STUDY_COUNT, '
                        'SUM(s.TOTAL_EFFECTIVE_DOSE_IN_MSV) AS TOTAL_DOSE_MSV, MAX(s.TOTAL_EFFECTIVE_DOSE_IN_MSV) AS MAX_STUDY_DOSE_MSV '
                        'FROM study s JOIN patient p ON p.ID=s.PATIENT_KEY WHERE s.TOTAL_EFFECTIVE_DOSE_IN_MSV IS NOT NULL '
                        'GROUP BY p.ID ORDER BY TOTAL_DOSE_MSV DESC LIMIT %s', (limit,))


def high_dose_studies(min_dose_msv=None, limit=20, reveal_identifiers=False):
    condition = 's.TOTAL_EFFECTIVE_DOSE_IN_MSV IS NOT NULL'
    params = []
    if min_dose_msv is not None:
        condition += ' AND s.TOTAL_EFFECTIVE_DOSE_IN_MSV>=%s'
        params.append(min_dose_msv)
    with connection() as db:
        return rows(db, f'SELECT s.ID, s.STUDY_ID, s.MODALITY, s.STUDY_DATE, s.TOTAL_EFFECTIVE_DOSE_IN_MSV, '
                        f'{_patient_label_column(reveal_identifiers)} AS PATIENT_LABEL FROM study s JOIN patient p ON p.ID=s.PATIENT_KEY '
                        f'WHERE {condition} ORDER BY s.TOTAL_EFFECTIVE_DOSE_IN_MSV DESC LIMIT %s', tuple(params) + (limit,))


def message_bytes(message_id):
    with connection() as db:
        result = rows(db, 'SELECT OCTET_LENGTH(MESSAGE_DATA) AS size FROM dicom_message_data WHERE DICOM_MESSAGE_ID=%s', (message_id,))
        if not result:
            raise ValueError('The stored DICOM payload is unavailable for this message.')
        if not result[0]['size'] or result[0]['size'] > 16 * 1024 * 1024:
            raise ValueError('The payload is empty or exceeds the 16 MB inspection limit.')
        return rows(db, 'SELECT MESSAGE_DATA FROM dicom_message_data WHERE DICOM_MESSAGE_ID=%s', (message_id,))[0]['MESSAGE_DATA']


def message_payloads(ids):
    """Stored payloads for several messages over ONE connection. Returns {id: bytes}; a message that cannot be read maps to a ValueError."""
    found = {}
    with connection() as db:
        for message_id in ids:
            size = rows(db, 'SELECT OCTET_LENGTH(MESSAGE_DATA) AS size FROM dicom_message_data WHERE DICOM_MESSAGE_ID=%s', (message_id,))
            if not size:
                found[message_id] = ValueError('The stored DICOM payload is unavailable for this message.')
            elif not size[0]['size'] or size[0]['size'] > 16 * 1024 * 1024:
                found[message_id] = ValueError('The payload is empty or exceeds the 16 MB inspection limit.')
            else:
                found[message_id] = rows(db, 'SELECT MESSAGE_DATA FROM dicom_message_data WHERE DICOM_MESSAGE_ID=%s', (message_id,))[0]['MESSAGE_DATA']
    return found


def deid_profiles():
    with connection() as db:
        configs = rows(db, "SELECT FACILITY_KEY, PARAM_VALUE FROM configuration WHERE PARAM_NAME='DEID_TEMPLATE_TO_USE_FOR_DATALINK' LIMIT 50")
        templates = rows(db, "SELECT t.ID, t.TEMPLATE_CODE, d.TEMPLATE_DATA FROM message_template t "
                             "JOIN message_template_data d ON d.MESSAGE_TEMPLATE_ID=t.ID "
                             "WHERE d.TEMPLATE_DATA LIKE 'Tag;Prefix;Rule%' LIMIT 30")
        return configs, templates


def translator_drift(code, local_mappings):
    with connection() as db:
        chain, effective, seen = [], {}, set()
        translators = rows(db, 'SELECT ID, CODE, PARENT_TRANSLATOR_KEY FROM translator WHERE CODE=%s LIMIT 1', (code,))
        while translators and translators[0]['ID'] not in seen:
            translator = translators[0]
            seen.add(translator['ID'])
            chain.append(translator['CODE'])
            elements = rows(db, 'SELECT e.ELEMENT_NAME, e.FORMULA, e.FORMULA_SEPARATOR, e.REFERENCE_ELEMENT, e.CONTROL_ELEMENT, '
                                'e.REFERENCE_ELEMENT_LEVEL, e.IS_REF_RELATIVE_PATH, e.OVERRIDE_VR, e.CUMULATED_VALUE, e.GET_ALL_REPEATED_VALUES, '
                                'd.DICOM_TAG, d.VR FROM translator_element e LEFT JOIN dictionnary_element d '
                                'ON d.ID=e.DICTIONNARY_ELEMENT_KEY WHERE e.TRANSLATOR_KEY=%s ORDER BY e.ID', (translator['ID'],))
            own = {e['ELEMENT_NAME']: e for e in elements}
            for name, element in own.items():
                effective.setdefault(name, element)
            parent = translator['PARENT_TRANSLATOR_KEY']
            translators = rows(db, 'SELECT ID,CODE,PARENT_TRANSLATOR_KEY FROM translator WHERE ID=%s', (parent,)) if parent is not None else []
        local = {m['name']: m for m in local_mappings}
        changes = []
        fields = {'path': 'DICOM_TAG', 'formula': 'FORMULA', 'separator': 'FORMULA_SEPARATOR',
                  'reference': 'REFERENCE_ELEMENT', 'control': 'CONTROL_ELEMENT', 'reference_level': 'REFERENCE_ELEMENT_LEVEL',
                  'relative_path': 'IS_REF_RELATIVE_PATH', 'cumulated': 'CUMULATED_VALUE', 'repeated': 'GET_ALL_REPEATED_VALUES'}
        for name in sorted(set(local) | set(effective)):
            a, b = local.get(name), effective.get(name)
            changed = [] if a and b else ['mapping presence']
            if a and b:
                changed = [key for key, column in fields.items() if str(a.get(key) if key not in ('cumulated', 'repeated') else int(a.get(key))) != str(b.get(column))]
                if a['vr'] != (b['OVERRIDE_VR'] or b['VR']):
                    changed.append('vr')
            if changed:
                changes.append({'name': name, 'changed': changed, 'local_path': a['path'] if a else None,
                                'deployed_path': b['DICOM_TAG'] if b else None,
                                'local_formula': a['formula'] if a else None, 'deployed_formula': b['FORMULA'] if b else None})
        return {'deployed_found': bool(chain), 'chain': chain, 'differences': changes, 'compared': len(set(local) | set(effective)),
                'note': 'Current database configuration compared with the local dictionary snapshot; historical configuration is unknown.'}
