-- ############################################################
-- DEPRECATED -- leaves traces. This one never touched metadata, dicom_message_data,
-- dicom_raw_image_data, dicom_association, us_serie, mr_serie, or the *_study_alert tables,
-- and its list goes stale with every migration.
-- Use dw_cleanup_install.sql -> CALL dw_cleanup_study('<uid>', 0); CALL dw_orphan_sweep(0);
-- Kept for reference. See README.md.
-- ############################################################
--
-- Robust cleanup for one test study, by STUDY_INSTANCE_UID.
-- Deletes every table that references SERIE/STUDY (directly, via FK, or via shared-PK JPA joined
-- inheritance for the modality subtypes), in correct child-before-parent order, plus the DICOM-pipeline
-- and metadata tables that are keyed by UID/polymorphic reference rather than a DB FK.
--
-- Built from a full grep of commons/Migration/**/*.sql for "REFERENCES serie"/"REFERENCES study", plus the
-- @Inheritance(JOINED) modality subtype tables (CT/NM/MG/RF/XA), which share the parent's PK but have no
-- enforced DB FK -- still must be deleted first or the parent delete leaves an orphaned subtype row.
--
-- Caveat: this list reflects what's in the migration files as of 2026-08-12. Schema drifts across ~99
-- migration files touching these same tables over time -- if a delete below errors with a FK violation,
-- check information_schema.KEY_COLUMN_USAGE for that table against your actual DB before assuming this
-- script is wrong; it may mean a newer/older FK exists that this script doesn't know about yet.
--
-- Usage: set the UID below, run inside a transaction, eyeball the row counts, COMMIT or ROLLBACK.

START TRANSACTION;

SET @study_instance_uid = '<STUDY_INSTANCE_UID_HERE>';

SET @study_id = (SELECT id FROM study WHERE study_instance_uid = @study_instance_uid);

-- Capture the affected SERIE ids up front (avoids "can't specify target table for update in FROM clause"
-- once we start deleting from serie itself).
CREATE TEMPORARY TABLE tmp_cleanup_serie_ids AS
SELECT id FROM serie WHERE study_key = @study_id;

-- --- Deepest children first ---

-- IMAGE and its own children
DELETE FROM ct_image WHERE image_id IN (SELECT id FROM image WHERE serie_key IN (SELECT id FROM tmp_cleanup_serie_ids));
DELETE FROM image WHERE serie_key IN (SELECT id FROM tmp_cleanup_serie_ids);

-- Direct SERIE children
DELETE FROM acquisition_duration_audit WHERE serie_key IN (SELECT id FROM tmp_cleanup_serie_ids);
DELETE FROM mr_serie_operator WHERE serie_key IN (SELECT id FROM tmp_cleanup_serie_ids);
DELETE FROM mr_serie_performing_physician WHERE serie_key IN (SELECT id FROM tmp_cleanup_serie_ids);
DELETE FROM xray_filter_series WHERE serie_key IN (SELECT id FROM tmp_cleanup_serie_ids);
DELETE FROM dose_estimate_group WHERE series_key IN (SELECT id FROM tmp_cleanup_serie_ids);
DELETE FROM anatomical_stage_detected WHERE serie_key IN (SELECT id FROM tmp_cleanup_serie_ids);
DELETE FROM justification_series WHERE series_key IN (SELECT id FROM tmp_cleanup_serie_ids);
DELETE FROM raised_alert WHERE triggering_serie_key IN (SELECT id FROM tmp_cleanup_serie_ids);
DELETE FROM raised_drl_alert WHERE triggering_serie_key IN (SELECT id FROM tmp_cleanup_serie_ids);
DELETE FROM raised_lexicon_alert WHERE triggering_serie_key IN (SELECT id FROM tmp_cleanup_serie_ids);
DELETE FROM drl_series_matching WHERE series_key IN (SELECT id FROM tmp_cleanup_serie_ids);
DELETE FROM screenshot WHERE serie_key IN (SELECT id FROM tmp_cleanup_serie_ids) OR study_key = @study_id;

-- Modality subtype-of-SERIE rows (JPA joined inheritance, same PK as serie.id, no DB FK)
DELETE FROM ct_serie WHERE id IN (SELECT id FROM tmp_cleanup_serie_ids);
DELETE FROM nm_serie WHERE id IN (SELECT id FROM tmp_cleanup_serie_ids);
DELETE FROM mg_serie WHERE id IN (SELECT id FROM tmp_cleanup_serie_ids);
DELETE FROM rf_serie WHERE id IN (SELECT id FROM tmp_cleanup_serie_ids);
DELETE FROM xa_serie WHERE id IN (SELECT id FROM tmp_cleanup_serie_ids);

-- SERIE itself (child of STUDY)
DELETE FROM serie WHERE id IN (SELECT id FROM tmp_cleanup_serie_ids);

-- Direct STUDY children
DELETE FROM clinical_context WHERE study_key = @study_id;
DELETE FROM contrast_information WHERE study_key = @study_id;
DELETE FROM alert_binding WHERE triggering_study_key = @study_id;
DELETE FROM iq_vote WHERE study_key = @study_id;
DELETE FROM justification_study WHERE study_key = @study_id;
DELETE FROM alert_generator_fifo WHERE study_key = @study_id;
DELETE FROM form WHERE study_key = @study_id;
DELETE FROM log_organ_dose_conceptus_history WHERE study_key = @study_id;
DELETE FROM petct_device_linkage WHERE study_id_ct = @study_id OR study_id_nm = @study_id;
DELETE FROM computable WHERE study_instance_uid = @study_instance_uid;

-- Modality subtype-of-STUDY rows (JPA joined inheritance, same PK as study.id, no DB FK)
DELETE FROM ct_study WHERE id = @study_id;
DELETE FROM nm_study WHERE id = @study_id;
DELETE FROM mg_study WHERE id = @study_id;
DELETE FROM rf_study WHERE id = @study_id;
DELETE FROM xa_study WHERE id = @study_id;

-- STUDY itself, last
DELETE FROM study WHERE id = @study_id;

-- --- Not enforced by DB FK, keyed by UID/polymorphic reference instead ---

-- DICOM ingestion pipeline (SerphyLink side) -- keyed by string UID, not study.id/serie.id
DELETE FROM dicom_instance WHERE study_instance_uid = @study_instance_uid;
DELETE FROM dicom_message WHERE study_instance_uid = @study_instance_uid;
DELETE FROM dicom_raw_image WHERE study_instance_uid = @study_instance_uid;
DELETE FROM dicom_series WHERE study_instance_uid = @study_instance_uid;
-- dicom_equipment is typically per-AE/device, not per-study -- leave alone unless you know it's test-only data.

-- Generic metadata side-table -- polymorphic, only clean up if you know which LINKED_ENTITY_CLASS values
-- correspond to the serie/study/image ids you just captured. Uncomment and fill in once confirmed:
-- DELETE FROM metadata WHERE linked_entity_id IN (SELECT id FROM tmp_cleanup_serie_ids) AND linked_entity_class = 'Serie';

DROP TEMPORARY TABLE tmp_cleanup_serie_ids;

-- Review the row counts/output above. If everything looks right:
-- COMMIT;
-- If anything looks off:
-- ROLLBACK;
