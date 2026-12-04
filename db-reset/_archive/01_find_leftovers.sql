-- =====================================================================================
-- Finds the leftover traces. Read-only. Plain SQL -- no DELIMITER, no procedures.
--
-- TWO STEPS:
--   1. Run the SELECT below. It returns ONE row, ONE cell, containing a generated query.
--   2. Copy that cell's contents, run it. The result lists every table that still holds
--      rows, biggest first. Paste THAT back to me.
--
-- Best sequence: run your existing reset script first, then run this. Whatever comes back
-- non-empty and isn't configuration is a trace -- and that is the list I need to write you
-- an exact flat DELETE script.
-- =====================================================================================

SET SESSION group_concat_max_len = 4194304;


-- ── STEP 1: generate the row-count query ─────────────────────────────────────────────
-- Restricted to tables that carry a link to a study / series / image / DICOM UID, so the
-- output stays small. Configuration tables with no such link are skipped automatically.
SELECT CONCAT(
         'SELECT * FROM (',
         GROUP_CONCAT(
           CONCAT('SELECT ''', t.TABLE_NAME, ''' AS tbl, COUNT(*) AS rows_left FROM `', t.TABLE_NAME, '`')
           SEPARATOR ' UNION ALL '),
         ') x WHERE rows_left > 0 ORDER BY rows_left DESC, tbl;'
       ) AS copy_this_cell_and_run_it
  FROM information_schema.TABLES t
 WHERE t.TABLE_SCHEMA = DATABASE()
   AND t.TABLE_TYPE = 'BASE TABLE'
   AND EXISTS (
         SELECT 1 FROM information_schema.COLUMNS c
          WHERE c.TABLE_SCHEMA = t.TABLE_SCHEMA
            AND c.TABLE_NAME   = t.TABLE_NAME
            AND (   c.COLUMN_NAME LIKE '%study%'
                 OR c.COLUMN_NAME LIKE '%serie%'
                 OR c.COLUMN_NAME LIKE '%image%'
                 OR c.COLUMN_NAME LIKE '%instance_uid%'
                 OR c.COLUMN_NAME LIKE '%linked_entity%' )
       );


-- ── STEP 1b (only if the above returns nothing useful): same thing, ALL tables ────────
-- Wider net. The output cell will be large -- if your client truncates it, use 1a instead.
/*
SELECT CONCAT(
         'SELECT * FROM (',
         GROUP_CONCAT(
           CONCAT('SELECT ''', TABLE_NAME, ''' AS tbl, COUNT(*) AS rows_left FROM `', TABLE_NAME, '`')
           SEPARATOR ' UNION ALL '),
         ') x WHERE rows_left > 0 ORDER BY rows_left DESC, tbl;'
       ) AS copy_this_cell_and_run_it
  FROM information_schema.TABLES
 WHERE TABLE_SCHEMA = DATABASE() AND TABLE_TYPE = 'BASE TABLE';
*/
