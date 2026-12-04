-- =====================================================================================
-- 2 of 2 -- DoseWatch side
--
-- Clears every study, series and image plus every table that hangs off them.
-- Deletes child-before-parent, with FK checks off so order can't bite you.
--
-- KEPT (configuration, not ingested data):
--   patient and patient config, dicom_equipment, devices, protocols, users/roles,
--   DRL definitions, lexicon definitions, alert DEFINITIONS.
--   Only *raised* alerts are deleted -- those are per-study results, not config.
--
-- THIS SCRIPT COMMITS. There is no manual COMMIT step to forget.
--
-- Run:  mysql -u <user> -p <db> < 2_clean_dosewatch_studies.sql
-- AFTER running: restart DoseWatch / SerphyLink. EclipseLink keeps a shared L2 entity
-- cache and does not know you deleted rows underneath it.
-- =====================================================================================

SET FOREIGN_KEY_CHECKS = 0;

-- ── image level ──────────────────────────────────────────────────────────────────────
DELETE FROM ct_image;
DELETE FROM image;

-- ── polymorphic metadata side tables (linked by entity id + class, no FK) ─────────────
DELETE FROM metadata;
DELETE FROM metadata_reference;

-- ── series-level children ────────────────────────────────────────────────────────────
DELETE FROM acquisition_duration_audit;
DELETE FROM dose_estimate_group;
DELETE FROM anatomical_stage_detected;
DELETE FROM justification_series;
DELETE FROM raised_alert;
DELETE FROM raised_drl_alert;
DELETE FROM raised_lexicon_alert;

-- ── series subtype rows (shared PK with serie.id, no FK -- must go before serie) ──────
DELETE FROM ct_serie;
DELETE FROM mg_serie;
DELETE FROM rf_serie;
DELETE FROM xa_serie;
DELETE FROM us_serie;
DELETE FROM mr_serie;
DELETE FROM nm_serie;

-- ── study-level children ─────────────────────────────────────────────────────────────
DELETE FROM ct_study_alert;
DELETE FROM mg_study_alert;
DELETE FROM rf_study_alert;
DELETE FROM xa_study_alert;
DELETE FROM clinical_context;
DELETE FROM alert_binding;
DELETE FROM iq_vote;
DELETE FROM justification_study;
DELETE FROM petct_device_linkage;
DELETE FROM computable;

-- ── study subtype rows (shared PK with study.id, no FK -- must go before study) ───────
DELETE FROM ct_study;
DELETE FROM mg_study;
DELETE FROM rf_study;
DELETE FROM xa_study;
DELETE FROM us_study;
DELETE FROM mr_study;
DELETE FROM nm_study;

-- ── core, last ───────────────────────────────────────────────────────────────────────
DELETE FROM serie;
DELETE FROM study;

-- ── OPTIONAL: these did not exist in this DB as of 2026-08-12. If a newer migration
-- ── added any of them, uncomment the matching line -- otherwise you get error 1146.
-- DELETE FROM screenshot;
-- DELETE FROM contrast_information;
-- DELETE FROM alert_generator_fifo;
-- DELETE FROM form;
-- DELETE FROM log_organ_dose_conceptus_history;
-- DELETE FROM drl_series_matching;
-- DELETE FROM xray_filter_series;
-- DELETE FROM mr_serie_operator;
-- DELETE FROM mr_serie_performing_physician;
-- DELETE FROM pt_serie;
-- DELETE FROM pt_study;
-- DELETE FROM dx_serie;
-- DELETE FROM dx_study;

SET FOREIGN_KEY_CHECKS = 1;

COMMIT;

-- ── verify: all zero ─────────────────────────────────────────────────────────────────
SELECT 'study'      AS tbl, COUNT(*) AS rows_left FROM study
UNION ALL SELECT 'serie',    COUNT(*) FROM serie
UNION ALL SELECT 'image',    COUNT(*) FROM image
UNION ALL SELECT 'ct_image', COUNT(*) FROM ct_image
UNION ALL SELECT 'metadata', COUNT(*) FROM metadata
UNION ALL SELECT 'computable', COUNT(*) FROM computable;

-- ── leftover trace check: any table still holding a study/serie/image link.
-- ── Returns one cell containing a query -- copy it out and run it. Should come back empty.
SET SESSION group_concat_max_len = 4194304;
SELECT CONCAT('SELECT * FROM (',
         GROUP_CONCAT(CONCAT('SELECT ''', t.TABLE_NAME, ''' AS tbl, COUNT(*) AS rows_left FROM `', t.TABLE_NAME, '`')
                      SEPARATOR ' UNION ALL '),
       ') x WHERE rows_left > 0 ORDER BY rows_left DESC;') AS copy_this_cell_and_run_it
  FROM information_schema.TABLES t
 WHERE t.TABLE_SCHEMA = DATABASE() AND t.TABLE_TYPE = 'BASE TABLE'
   AND t.TABLE_NAME NOT LIKE 'patient%'
   AND EXISTS (SELECT 1 FROM information_schema.COLUMNS c
                WHERE c.TABLE_SCHEMA = t.TABLE_SCHEMA AND c.TABLE_NAME = t.TABLE_NAME
                  AND (   c.COLUMN_NAME LIKE '%study%'   OR c.COLUMN_NAME LIKE '%serie%'
                       OR c.COLUMN_NAME LIKE '%image%'   OR c.COLUMN_NAME LIKE '%instance_uid%'
                       OR c.COLUMN_NAME LIKE '%linked_entity%'));
