"""Read-only intelligence aggregates. Persisted results are not runtime execution proof."""
import hashlib
import hmac
import secrets
from datetime import date, datetime, timezone
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from app import database, investigation

router = APIRouter(prefix='/api/intelligence')
PSEUDONYM_KEY = secrets.token_bytes(32)


class Scope(BaseModel):
    model_config = ConfigDict(extra='forbid')
    connection: str = Field(min_length=1, max_length=80)
    date_from: date | None = None
    date_to: date | None = None
    modality: str = Field(default='', max_length=8)


@router.post('/overview')
def overview(scope: Scope):
    if scope.date_from and scope.date_to and scope.date_from > scope.date_to:
        raise HTTPException(422, 'Start date must precede end date.')
    try:
        item = investigation.lookup(scope.connection)
        if item.get('simulated'):
            raise ValueError('Only connected databases are supported.')
        result = {'database': investigation.identity(item), 'generated_at': datetime.now(timezone.utc).isoformat(),
                  'scope': scope.model_dump(mode='json'), 'evidence': 'Verified database', 'errors': [],
                  'limitations': ['Persisted values establish stored results, not which tags were consumed at runtime.',
                    'No validated forecast or clinical risk model is configured.',
                    'Study totals cover the selected filter; ranked lists are limited to 50 groups.',
                    'Date scope uses study.DT_CREATED (record creation), not necessarily acquisition time.',
                    'Patient tokens are session-specific and are not cross-database identity links.']}
        with database.connection(investigation.settings(item)) as db:
            schema = {}
            for row in database.rows(db, 'SELECT TABLE_NAME,COLUMN_NAME FROM information_schema.COLUMNS WHERE TABLE_SCHEMA=DATABASE()'):
                schema.setdefault(row['TABLE_NAME'].lower(), set()).add(row['COLUMN_NAME'].upper())

            def has(t, *columns):
                return all(c.upper() in schema.get(t, set()) for c in columns)

            if not has('study', 'ID', 'DT_CREATED', 'MODALITY'):
                raise ValueError('Study schema adapter required.')
            predicates, params = ['1=1'], []
            if scope.date_from:
                predicates.append('s.DT_CREATED >= %s'); params.append(scope.date_from)
            if scope.date_to:
                predicates.append('s.DT_CREATED < DATE_ADD(%s, INTERVAL 1 DAY)'); params.append(scope.date_to)
            if scope.modality:
                predicates.append('s.MODALITY=%s'); params.append(scope.modality)
            where = ' AND '.join(predicates)

            def read(name, sql, required):
                if not all(has(t, *cols) for t, cols in required):
                    result[name] = None
                    result['errors'].append({'feature': name, 'reason': 'Required schema fields unavailable.'})
                    return
                try:
                    result[name] = database.rows(db, sql, tuple(params))
                except database.DatabaseUnavailable:
                    raise
                except Exception:
                    result[name] = None
                    result['errors'].append({'feature': name, 'reason': 'Aggregate unavailable; review schema adapter.'})

            read('studies', f'SELECT COUNT(*) AS total,MIN(s.DT_CREATED) AS first_record,MAX(s.DT_CREATED) AS last_record,'
                 f'COUNT(s.STUDY_INSTANCE_UID) AS uid_present,COUNT(s.TRANSLATOR_CODE) AS translator_present,'
                 f'COUNT(DISTINCT s.PATIENT_KEY) AS patients, SUM(CASE WHEN s.IN_PROGRESS=1 THEN 1 ELSE 0 END) AS in_progress '
                 f'FROM study s WHERE {where}', [('study', ['STUDY_INSTANCE_UID','TRANSLATOR_CODE','PATIENT_KEY','IN_PROGRESS'])])
            read('modalities', f'SELECT s.MODALITY AS modality,COUNT(*) AS studies FROM study s WHERE {where} GROUP BY s.MODALITY ORDER BY studies DESC LIMIT 50', [])
            read('trend', f'SELECT DATE(s.DT_CREATED) AS day,COUNT(*) AS studies FROM study s WHERE {where} GROUP BY DATE(s.DT_CREATED) ORDER BY day DESC LIMIT 90', [])
            read('translators', f'SELECT s.TRANSLATOR_CODE AS translator,COUNT(*) AS studies FROM study s WHERE {where} GROUP BY s.TRANSLATOR_CODE ORDER BY studies DESC LIMIT 50', [('study',['TRANSLATOR_CODE'])])
            read('ct', f'SELECT COUNT(*) AS ct_studies, COUNT(c.CTDI_VOL_MAX) AS ctdi_available,AVG(c.CTDI_VOL_MAX) AS avg_ctdi_max_mgy,MAX(c.CTDI_VOL_MAX) AS max_ctdi_mgy,'
                 f'COUNT(c.CT_DOSE_LENGTH_PRODUCT_TOTAL) AS dlp_available,AVG(c.CT_DOSE_LENGTH_PRODUCT_TOTAL) AS avg_dlp_mgy_cm,'
                 f'COUNT(c.IQ_SCORE_MIN) AS iq_available FROM ct_study c JOIN study s ON s.ID=c.ID WHERE {where}',
                 [('ct_study',['ID','CTDI_VOL_MAX','CT_DOSE_LENGTH_PRODUCT_TOTAL','IQ_SCORE_MIN'])])
            read('series_outputs', f'SELECT COUNT(*) AS ct_series,COUNT(c.CTDI_VOL_SSDE) AS ssde_available,COUNT(c.WE_DIAMETER_TG_220) AS wed_available,'
                 f'COUNT(c.IQ_SCORE) AS iq_available,AVG(c.CTDI_VOL_SSDE) AS avg_ssde_stored,AVG(c.WE_DIAMETER_TG_220) AS avg_wed_stored,'
                 f'AVG(c.IQ_SCORE) AS avg_iq_stored FROM ct_serie c JOIN serie e ON e.ID=c.ID JOIN study s ON s.ID=e.STUDY_KEY WHERE {where}',
                 [('ct_serie',['ID','CTDI_VOL_SSDE','WE_DIAMETER_TG_220','IQ_SCORE']),('serie',['ID','STUDY_KEY'])])
            read('scanners', f'SELECT s.AE_KEY AS scanner_key,COUNT(*) AS studies,COUNT(c.CTDI_VOL_MAX) AS ctdi_available,'
                 f'AVG(c.CTDI_VOL_MAX) AS avg_ctdi_max_mgy,AVG(c.CT_DOSE_LENGTH_PRODUCT_TOTAL) AS avg_dlp_mgy_cm '
                 f'FROM study s LEFT JOIN ct_study c ON c.ID=s.ID WHERE {where} GROUP BY s.AE_KEY ORDER BY studies DESC LIMIT 50',
                 [('study',['AE_KEY']),('ct_study',['ID','CTDI_VOL_MAX','CT_DOSE_LENGTH_PRODUCT_TOTAL'])])
            read('protocols', f'SELECT c.PROTOCOL_KEY AS protocol_key,COUNT(*) AS studies,AVG(c.CTDI_VOL_MAX) AS avg_ctdi_max_mgy,'
                 f'AVG(c.CT_DOSE_LENGTH_PRODUCT_TOTAL) AS avg_dlp_mgy_cm FROM ct_study c JOIN study s ON s.ID=c.ID WHERE {where} '
                 f'GROUP BY c.PROTOCOL_KEY ORDER BY studies DESC LIMIT 50', [('ct_study',['ID','PROTOCOL_KEY','CTDI_VOL_MAX','CT_DOSE_LENGTH_PRODUCT_TOTAL'])])
            read('message_states', f'SELECT m.PROCESSING_STAGE AS stage,m.PROCESSING_RETURN_CODE AS return_code,COUNT(*) AS messages '
                 f'FROM dicom_message m WHERE EXISTS (SELECT 1 FROM study s WHERE s.STUDY_INSTANCE_UID=m.STUDY_INSTANCE_UID AND {where}) '
                 f'GROUP BY m.PROCESSING_STAGE,m.PROCESSING_RETURN_CODE ORDER BY messages DESC LIMIT 50',
                 [('study',['STUDY_INSTANCE_UID']),('dicom_message',['STUDY_INSTANCE_UID','PROCESSING_STAGE','PROCESSING_RETURN_CODE'])])
            read('patients', f'SELECT s.PATIENT_KEY AS patient_key,COUNT(*) AS studies,MIN(s.DT_CREATED) AS first_record,MAX(s.DT_CREATED) AS last_record '
                 f'FROM study s WHERE {where} AND s.PATIENT_KEY IS NOT NULL GROUP BY s.PATIENT_KEY ORDER BY studies DESC LIMIT 50', [('study',['PATIENT_KEY'])])
            for row in result.get('patients') or []:
                key = row.pop('patient_key')
                row['patient_token'] = 'P-' + hmac.new(PSEUDONYM_KEY, f'{item["id"]}:{key}'.encode(), hashlib.sha256).hexdigest()[:12]
            read('organ_results', f'SELECT o.ORGAN_KEY AS organ_key,COUNT(*) AS stored_results,COUNT(o.ABSORBED_DOSE_IN_MGY) AS dose_available,'
                 f'AVG(o.ABSORBED_DOSE_IN_MGY) AS avg_absorbed_dose_mgy FROM organ_dose_estimate o JOIN dose_estimate_group g ON g.ID=o.DOSE_ESTIMATE_GROUP_KEY '
                 f'JOIN serie e ON e.ID=g.SERIES_KEY JOIN study s ON s.ID=e.STUDY_KEY WHERE {where} GROUP BY o.ORGAN_KEY ORDER BY stored_results DESC LIMIT 50',
                 [('organ_dose_estimate',['ORGAN_KEY','DOSE_ESTIMATE_GROUP_KEY','ABSORBED_DOSE_IN_MGY']),('dose_estimate_group',['ID','SERIES_KEY']),('serie',['ID','STUDY_KEY'])])
            result['schema_coverage'] = [{'table': t, 'available': t in schema} for t in ['study','ct_study','ct_serie','serie','dicom_message','organ_dose_estimate','dose_estimate_group','protocol','ae']]
        return result
    except (ValueError, database.DatabaseUnavailable) as exc:
        raise HTTPException(422, str(exc)) from None
