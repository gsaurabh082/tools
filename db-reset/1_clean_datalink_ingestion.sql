-- =====================================================================================
-- 1 of 2 -- DataLink / SerphyLink ingestion side
--
-- Clears the DICOM receive queue so the SAME study can be re-sent and reprocessed as new.
-- DICOM_SERIES has a unique index IX_SERIES_UNIQUE on (STUDY_INSTANCE_UID,
-- SERIES_INSTANCE_UID) -- leave one row behind and the re-send dies with error 1062.
--
-- THIS SCRIPT COMMITS. There is no manual COMMIT step to forget.
--
-- KEPT (configuration, not ingested data):  dicom_equipment  -- per-AE / device definitions
--
-- Run:  mysql -u <user> -p <db> < 1_clean_datalink_ingestion.sql
-- AFTER running: restart SerphyLink / DoseWatch. EclipseLink keeps a shared L2 entity
-- cache; it does not know you deleted rows underneath it.
-- =====================================================================================

SET FOREIGN_KEY_CHECKS = 0;

-- dicom_series.first_dicom_instance_key <-> dicom_instance form a cycle, so FK checks must
-- be off regardless of order.
DELETE FROM dicom_message_data;
DELETE FROM dicom_message;
DELETE FROM dicom_raw_image_data;
DELETE FROM dicom_raw_image;
DELETE FROM dicom_instance;
DELETE FROM dicom_series;
DELETE FROM dicom_association;

SET FOREIGN_KEY_CHECKS = 1;

COMMIT;

-- ── verify: every rows_left must be 0. If not, the delete did not stick. ──────────────
SELECT 'dicom_message'        AS tbl, COUNT(*) AS rows_left FROM dicom_message
UNION ALL SELECT 'dicom_message_data',   COUNT(*) FROM dicom_message_data
UNION ALL SELECT 'dicom_raw_image',      COUNT(*) FROM dicom_raw_image
UNION ALL SELECT 'dicom_raw_image_data', COUNT(*) FROM dicom_raw_image_data
UNION ALL SELECT 'dicom_instance',       COUNT(*) FROM dicom_instance
UNION ALL SELECT 'dicom_series',         COUNT(*) FROM dicom_series
UNION ALL SELECT 'dicom_association',    COUNT(*) FROM dicom_association;
