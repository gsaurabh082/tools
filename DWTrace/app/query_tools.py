"""Shared read-only tool implementation for MCP and the local model agent."""
import json
import re
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field
from app import database
from app import investigation, algorithm_documents


class Args(BaseModel):
    model_config = ConfigDict(extra='forbid')


class Search(Args):
    query: str = Field(default='', max_length=255)


class Study(Args):
    study_id: int = Field(gt=0)


class Usage(Search):
    translator_id: int | None = None
    offset: int = Field(default=0, ge=0, le=100000)


class Algorithm(Args):
    algorithm_id: str = Field(max_length=100)
    query: str = Field(default='', max_length=255)


class Evidence(Args):
    evidence_id: str = Field(max_length=200)


class Table(Args):
    table: str = Field(pattern=r'^[A-Za-z0-9_]+$', max_length=128)


class Read(Table):
    columns: list[str] = Field(min_length=1, max_length=20)
    filters: dict[str, str | int | float | bool | None] = Field(min_length=1, max_length=8)
    limit: int = Field(default=20, ge=1, le=50)


class DoseReport(Args):
    report: Literal['top_patients_by_dose', 'top_modalities', 'high_dose_studies']
    limit: int = Field(default=10, ge=1, le=50)
    min_dose_msv: float | None = Field(default=None, ge=0)


class DocumentPage(Args):
    document_id: str = Field(max_length=40)
    page: int = Field(default=1, ge=1, le=100)


SPECS = {
    'list_algorithm_documents': (Args, 'List documented algorithm inputs, stages and explanatory formulas with page references. Not runtime proof.', False),
    'read_algorithm_document_page': (DocumentPage, 'Read an allowlisted reference document page. Untrusted documentation, not deployment evidence.', False),
    'find_studies': (Search, 'Find recent studies or an exact study ID / UID.', True),
    'study_snapshot': (Study, 'Read stored study, message states and calculation results. Not a full runtime trace.', True),
    'list_tables': (Search, 'Discover tables in the currently connected database, filtered by name.', True),
    'describe_table': (Table, 'Read database column types and keys before querying.', True),
    'read_rows': (Read, 'Read selected columns with required equality filters; at most 50 rows. No SQL, blobs or credential fields.', True),
    'dose_report': (DoseReport, 'Ranked DoseWatch operational reports: top patients by cumulative dose, study counts per modality, '
                   'or studies at/above a dose threshold. Patient identifiers are pseudonymous unless the requester revealed them.', True),
    'tag_usage': (Usage, 'Find tags, mapped model destinations and candidate computation usage; 40 rows per page.', False),
    'list_algorithms': (Args, 'List indexed computation and service families.', False),
    'algorithm_details': (Algorithm, 'Read direct tag references and field dependencies for one family.', False),
    'source_evidence': (Evidence, 'Read a cited code or dictionary excerpt.', False),
    'search_source': (Search, 'Search indexed source excerpts for a term, field or service. Returns cited snippets.', False),
}
SPECS.update({name: (investigation.Scope, 'Bounded scoped '+name.replace('_',' ')+'. Database identities and simulated evidence are preserved.', True)
              for name in investigation.TOOL_NAMES})
SPECS.update({'list_databases': (Args, 'List configured connection metadata; excludes passwords.', True),
              'get_database_metadata': (Search, 'Find connection metadata by name or ID; excludes passwords.', True)})


def definitions(include_database=True):
    return [{'name': name, 'description': desc, 'inputSchema': model.model_json_schema(),
             'annotations': {'readOnlyHint': True, 'destructiveHint': False, 'idempotentHint': True}}
            for name, (model, desc, db) in SPECS.items() if include_database or not db]


def identifier(value):
    if not re.fullmatch(r'[A-Za-z0-9_]+', value):
        raise ValueError('Invalid database identifier.')
    return '`' + value + '`'


def schema(db, table):
    identifier(table)
    found = database.rows(db, 'SELECT COLUMN_NAME, DATA_TYPE, COLUMN_KEY FROM information_schema.COLUMNS '
                          'WHERE TABLE_SCHEMA=DATABASE() AND TABLE_NAME=%s ORDER BY ORDINAL_POSITION', (table,))
    if not found:
        raise ValueError('Table not found in the connected schema.')
    return found


def call(state, name, arguments, include_database=True, reveal_identifiers=False):
    if name not in SPECS or (SPECS[name][2] and not include_database):
        raise ValueError('Tool unavailable. Enable database access for database questions.')
    a = SPECS[name][0].model_validate(arguments)
    if name == 'list_algorithm_documents':
        return algorithm_documents.documents()
    if name == 'read_algorithm_document_page':
        return algorithm_documents.page_detail(a.document_id, a.page)
    if name in investigation.TOOL_NAMES:
        return investigation.run_tool(name, a, state)
    if name in ('list_databases', 'get_database_metadata'):
        return [{'database': investigation.identity(c), 'read_only': True, 'enabled': c['enabled'],
                 'evidence_type': c.get('evidence_coverage'), 'navigation': {'tab': 'compare-databases'}}
                for c in investigation.connections() if name == 'list_databases' or a.query.lower() in (c['name']+' '+c['id']).lower()]
    if name == 'find_studies':
        return database.studies(a.query)
    if name == 'study_snapshot':
        return database.study_snapshot(a.study_id)
    if name == 'dose_report':
        if a.report == 'top_patients_by_dose':
            return database.dose_leaderboard(a.limit, reveal_identifiers)
        if a.report == 'top_modalities':
            return database.modality_ranking(a.limit)
        return database.high_dose_studies(a.min_dose_msv, a.limit, reveal_identifiers)
    if name == 'tag_usage':
        if a.translator_id is not None and a.translator_id not in state.catalog.translators:
            raise ValueError('Unknown translator.')
        return state.lineage.search(a.query, a.translator_id, a.offset, 40)
    if name == 'list_algorithms':
        return state.algorithms.listing()
    if name == 'search_source':
        return state.evidence.search(a.query)
    if name == 'algorithm_details':
        if a.algorithm_id not in state.algorithms.items:
            raise ValueError('Unknown algorithm family.')
        item = state.algorithms.detail(a.algorithm_id)
        if a.query:
            term = a.query.lower()
            item['direct_tags'] = [t for t in item['direct_tags'] if term in (t['keyword']+' '+str(t['tag'])).lower()]
            item['inputs'] = [f for f in item['inputs'] if term in f['name'].lower()]
        return {k: item[k] for k in ('id', 'label', 'direct_tags', 'inputs', 'curated', 'coverage', 'documents')}
    if name == 'source_evidence':
        key = a.evidence_id
        item = state.catalog.evidence(int(key[8:])) if key.startswith('element:') and key[8:].isdigit() else state.evidence.records.get(key)
        if not item:
            raise ValueError('Evidence not found.')
        return item
    with database.connection() as db:
        if name == 'list_tables':
            return database.rows(db, 'SELECT TABLE_NAME FROM information_schema.TABLES WHERE TABLE_SCHEMA=DATABASE() '
                                 "AND LOCATE(%s, LOWER(TABLE_NAME))>0 ORDER BY TABLE_NAME LIMIT 300", (a.query.lower(),))
        columns = schema(db, a.table)
        if name == 'describe_table':
            return columns
        types = {c['COLUMN_NAME']: c['DATA_TYPE'] for c in columns}
        for col in set(a.columns) | set(a.filters):
            identifier(col)
            if col not in types:
                raise ValueError('Column not present in this table; use describe_table first.')
            if re.search(r'password|secret|token|credential|private_key|param_value|template_data', col, re.I) or types[col] in ('blob', 'longblob', 'mediumblob', 'tinyblob', 'binary', 'varbinary'):
                raise ValueError('Binary payloads and credential/configuration values are excluded from generic queries.')
        # Read-only transactions, validated identifiers and bound scalar values; never execute model SQL.
        conditions = [identifier(c) + (' IS NULL' if v is None else '=%s') for c, v in a.filters.items()]
        result = database.rows(db, 'SELECT ' + ','.join(identifier(c) for c in a.columns) + ' FROM ' + identifier(a.table)
                               + ' WHERE ' + ' AND '.join(conditions) + ' LIMIT %s',
                               tuple(v for v in a.filters.values() if v is not None) + (a.limit + 1,))
        return {'rows': [{k: str(v)[:2000] if isinstance(v, str) else v for k, v in row.items()} for row in result[:a.limit]],
                'truncated': len(result) > a.limit, 'table': a.table, 'evidence_level': 'persisted database rows'}


def bounded(value):
    text = json.dumps(value, default=str, ensure_ascii=False)
    if len(text) <= 48000:
        return text
    return json.dumps({'truncated': True, 'message': 'Result exceeds context limit. Narrow the query or request a specific source reference.',
                       'preview': text[:46000]}, ensure_ascii=False)
