-- =====================================================================================
-- Run this, paste the output back. It reads schema metadata only -- no writes, no DELETEs,
-- no DELIMITER, no stored procedures. Three plain SELECTs.
--
-- From the output I can write you a single flat DELETE script with the exact tables and
-- exact column names in YOUR database -- including the ingestion-dedupe tables that have
-- to be cleared for a re-send of the same STUDY_INSTANCE_UID to be accepted as new.
-- =====================================================================================


-- ── Q1: every table, with row estimate. Tells me what actually exists. ───────────────
SELECT TABLE_NAME, TABLE_ROWS
  FROM information_schema.TABLES
 WHERE TABLE_SCHEMA = DATABASE()
   AND TABLE_TYPE = 'BASE TABLE'
 ORDER BY TABLE_NAME;


-- ── Q2: every foreign key. Tells me the delete order and the real FK column names. ───
SELECT TABLE_NAME        AS child_table,
       COLUMN_NAME       AS child_col,
       REFERENCED_TABLE_NAME AS parent_table,
       REFERENCED_COLUMN_NAME AS parent_col
  FROM information_schema.KEY_COLUMN_USAGE
 WHERE TABLE_SCHEMA = DATABASE()
   AND REFERENCED_TABLE_NAME IS NOT NULL
 ORDER BY REFERENCED_TABLE_NAME, TABLE_NAME, COLUMN_NAME;


-- ── Q3: every column that looks like a link to a study/series/image/patient, or a
--       DICOM UID. Catches the links that have no FK -- which is where the traces live.
SELECT TABLE_NAME,
       GROUP_CONCAT(COLUMN_NAME ORDER BY COLUMN_NAME SEPARATOR ', ') AS linking_columns
  FROM information_schema.COLUMNS
 WHERE TABLE_SCHEMA = DATABASE()
   AND (   COLUMN_NAME LIKE '%study%'
        OR COLUMN_NAME LIKE '%serie%'
        OR COLUMN_NAME LIKE '%image%'
        OR COLUMN_NAME LIKE '%instance_uid%'
        OR COLUMN_NAME LIKE '%patient%'
        OR COLUMN_NAME LIKE '%accession%'
        OR COLUMN_NAME LIKE '%linked_entity%' )
 GROUP BY TABLE_NAME
 ORDER BY TABLE_NAME;
