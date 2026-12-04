-- ############################################################
-- DEPRECATED -- leaves traces. Hard-coded table list; misses dicom_message_data /
-- dicom_raw_image_data orphans and anything added by a later migration.
-- Use dw_cleanup_install.sql -> CALL dw_reset_all(0); CALL dw_orphan_sweep(0);
-- Kept for reference. See README.md.
-- ############################################################
--
-- ============================================================
-- Reset DoseWatch DB to 0 studies + clear SerphyLink/DataLink
-- Usage: mysql -u <user> -p <database> < reset_studies-dl.sql
--
-- Plain DELETE statements only -- no DELIMITER, no stored procedures. Every table name below was
-- verified against information_schema.tables on the live DB (query_results.csv, 2026-08-12) before
-- being included, so nothing here should fail with "table doesn't exist". This DB's schema does not
-- have PT_SERIE/PT_STUDY (PET is folded into NM_SERIE/NM_STUDY), DX_SERIE/DX_STUDY,
-- MR_SERIE_OPERATOR/MR_SERIE_PERFORMING_PHYSICIAN, XRAY_FILTER_SERIES, DRL_SERIES_MATCHING,
-- SCREENSHOT, CONTRAST_INFORMATION, ALERT_GENERATOR_FIFO, FORM, or LOG_ORGAN_DOSE_CONCEPTUS_HISTORY --
-- those are deliberately left out here, not forgotten.
-- ============================================================

SET FOREIGN_KEY_CHECKS = 0;

-- ── SerphyLink / DataLink tables (DICOM ingestion queue) ─────
DELETE FROM dicom_message_data;
DELETE FROM dicom_message;
DELETE FROM dicom_raw_image_data;
DELETE FROM dicom_raw_image;
DELETE FROM dicom_instance;
DELETE FROM dicom_series;
DELETE FROM dicom_association;

-- ── Image-level tables (children of SERIE, via IMAGE) ────────
DELETE FROM ct_image;
DELETE FROM image;

-- ── Generic metadata side-table (polymorphic, no DB FK) ───────
DELETE FROM metadata;
DELETE FROM metadata_reference;

-- ── Other SERIE-referencing tables ────────────────────────────
DELETE FROM acquisition_duration_audit;
DELETE FROM dose_estimate_group;
DELETE FROM anatomical_stage_detected;
DELETE FROM justification_series;
DELETE FROM raised_alert;
DELETE FROM raised_drl_alert;
DELETE FROM raised_lexicon_alert;

-- ── Modality-specific SERIE tables ────────────────────────────
DELETE FROM ct_serie;
DELETE FROM mg_serie;
DELETE FROM rf_serie;
DELETE FROM xa_serie;
DELETE FROM us_serie;
DELETE FROM mr_serie;
DELETE FROM nm_serie;

-- ── Study alert tables ─────────────────────────────────────────
DELETE FROM ct_study_alert;
DELETE FROM mg_study_alert;
DELETE FROM rf_study_alert;
DELETE FROM xa_study_alert;

-- ── Other STUDY-referencing tables ──────────────────────────────
DELETE FROM clinical_context;
DELETE FROM alert_binding;
DELETE FROM iq_vote;
DELETE FROM justification_study;
DELETE FROM petct_device_linkage;
DELETE FROM computable;

-- ── Modality-specific STUDY tables ────────────────────────────
DELETE FROM ct_study;
DELETE FROM mg_study;
DELETE FROM rf_study;
DELETE FROM xa_study;
DELETE FROM us_study;
DELETE FROM mr_study;
DELETE FROM nm_study;

-- ── Core tables (last -- everything above referenced these) ────
DELETE FROM serie;
DELETE FROM study;

SET FOREIGN_KEY_CHECKS = 1;

-- ── Verify ─────────────────────────────────────────────────────
-- NOTE: DICOM_EQUIPMENT is deliberately NOT wiped -- it holds per-AE/device config, not per-study
-- data, and clearing it would break AE definitions that have nothing to do with which studies exist.
SELECT 'study count'           AS label, COUNT(*) AS total FROM study
UNION ALL
SELECT 'serie count',                    COUNT(*)           FROM serie
UNION ALL
SELECT 'image count',                    COUNT(*)           FROM image
UNION ALL
SELECT 'dicom_message count',            COUNT(*)           FROM dicom_message
UNION ALL
SELECT 'dicom_raw_image count',          COUNT(*)           FROM dicom_raw_image;
