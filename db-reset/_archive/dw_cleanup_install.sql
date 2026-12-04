-- #####################################################################################
-- THIS FILE ONLY WORKS VIA THE `mysql` / `mariadb` COMMAND-LINE CLIENT.
-- `DELIMITER` is a client-side directive, not a server statement. Any other client
-- (DBeaver's plain executor, Python connectors, JDBC, phpMyAdmin) sends it to the server
-- and gets: ERROR 1064 ... near 'DELIMITER $$'.
--
-- If you hit that error, don't use this file. Use dw_generate_plain_deletes.sql, which is
-- plain SQL and prints a flat DELETE script you can run anywhere.
-- #####################################################################################
--
-- =====================================================================================
-- DoseWatch DB cleanup toolkit -- schema-discovering version
--
-- WHY THIS EXISTS
--   The previous scripts (reset_studies.sql, reset_studies-dl.sql, Cleanup_Test_Study.sql)
--   used a HARD-CODED table list harvested from the migration files at one point in time.
--   Anything the list didn't know about -- a table added by a newer migration, a *_data
--   child of the DICOM queue, a joined-inheritance subtype, a polymorphic side table --
--   survived the wipe. That is the "traces of ingested study/serie" you are seeing.
--
--   These procedures carry no list. They interrogate information_schema at run time and
--   clean whatever is actually in YOUR database, including tables nobody wrote down.
--
-- INSTALL
--   mysql -u <user> -p <database> < dw_cleanup_install.sql
--   Creates 5 stored procedures. Creates no tables, deletes no data.
--
-- USE   (second argument: 1 = dry run / count only, 0 = actually delete)
--   CALL dw_audit_residue();                        -- what study/serie data is left?
--   CALL dw_reset_all(1);      CALL dw_reset_all(0);      -- wipe ALL studies
--   CALL dw_cleanup_study('1.2.840.113...', 1);           -- wipe ONE study by UID
--   CALL dw_orphan_sweep(1);   CALL dw_orphan_sweep(0);   -- rows whose parent is gone
--
-- SAFETY
--   Nothing here commits. Run inside START TRANSACTION, read the report each procedure
--   returns, then COMMIT or ROLLBACK yourself.
--
-- REQUIRES  MySQL 5.7+ / MariaDB 10.2+, and privileges CREATE ROUTINE + EXECUTE.
--   If CREATE PROCEDURE is not permitted on your instance, use
--   dw_generate_plain_deletes.sql instead -- it emits an equivalent flat DELETE script.
-- =====================================================================================

DELIMITER $$

-- ---------------------------------------------------------------------------
-- dw_find_targets
-- Builds TEMPORARY TABLE dw_targets = every table in this schema holding
-- study/serie-derived data. Six independent detectors; a table only has to be
-- caught by one of them.
-- ---------------------------------------------------------------------------
DROP PROCEDURE IF EXISTS dw_find_targets$$
CREATE PROCEDURE dw_find_targets()
BEGIN
  DROP TEMPORARY TABLE IF EXISTS dw_targets;
  CREATE TEMPORARY TABLE dw_targets (
    tname  VARCHAR(64) NOT NULL PRIMARY KEY,
    reason VARCHAR(32) NOT NULL
  );

  INSERT INTO dw_targets (tname, reason)
  SELECT u.tname, MIN(u.reason)
  FROM (
    -- (1) direct FK to study/serie
    SELECT LOWER(k.TABLE_NAME) AS tname, 'fk-L1' AS reason
      FROM information_schema.KEY_COLUMN_USAGE k
     WHERE k.TABLE_SCHEMA = DATABASE()
       AND LOWER(k.REFERENCED_TABLE_NAME) IN ('study','serie')

    UNION ALL
    -- (2) FK to something that has a FK to study/serie  (ct_image -> image -> serie)
    SELECT LOWER(k2.TABLE_NAME), 'fk-L2'
      FROM information_schema.KEY_COLUMN_USAGE k1
      JOIN information_schema.KEY_COLUMN_USAGE k2
        ON k2.TABLE_SCHEMA = k1.TABLE_SCHEMA
       AND LOWER(k2.REFERENCED_TABLE_NAME) = LOWER(k1.TABLE_NAME)
     WHERE k1.TABLE_SCHEMA = DATABASE()
       AND LOWER(k1.REFERENCED_TABLE_NAME) IN ('study','serie')

    UNION ALL
    -- (3) one level deeper still
    SELECT LOWER(k3.TABLE_NAME), 'fk-L3'
      FROM information_schema.KEY_COLUMN_USAGE k1
      JOIN information_schema.KEY_COLUMN_USAGE k2
        ON k2.TABLE_SCHEMA = k1.TABLE_SCHEMA
       AND LOWER(k2.REFERENCED_TABLE_NAME) = LOWER(k1.TABLE_NAME)
      JOIN information_schema.KEY_COLUMN_USAGE k3
        ON k3.TABLE_SCHEMA = k2.TABLE_SCHEMA
       AND LOWER(k3.REFERENCED_TABLE_NAME) = LOWER(k2.TABLE_NAME)
     WHERE k1.TABLE_SCHEMA = DATABASE()
       AND LOWER(k1.REFERENCED_TABLE_NAME) IN ('study','serie')

    UNION ALL
    -- (4) carries a study/serie key column even with no DB-level FK
    SELECT LOWER(c.TABLE_NAME), 'key-column'
      FROM information_schema.COLUMNS c
      JOIN information_schema.TABLES t
        ON t.TABLE_SCHEMA = c.TABLE_SCHEMA AND t.TABLE_NAME = c.TABLE_NAME
       AND t.TABLE_TYPE = 'BASE TABLE'
     WHERE c.TABLE_SCHEMA = DATABASE()
       AND LOWER(c.COLUMN_NAME) IN (
             'study_key','serie_key','series_key','image_key',
             'triggering_study_key','triggering_serie_key',
             'study_id_ct','study_id_nm',
             'study_instance_uid','series_instance_uid','sop_instance_uid')

    UNION ALL
    -- (5) joined-inheritance subtypes and the DICOM ingestion queue: neither a FK
    --     nor a key column, only a naming convention
    SELECT LOWER(t.TABLE_NAME), 'name-pattern'
      FROM information_schema.TABLES t
     WHERE t.TABLE_SCHEMA = DATABASE()
       AND t.TABLE_TYPE = 'BASE TABLE'
       AND (   LOWER(t.TABLE_NAME) REGEXP '^[a-z0-9]+_(serie|series|study|image)(_[a-z0-9_]+)?$'
            OR LOWER(t.TABLE_NAME) LIKE 'dicom\_%' )

    UNION ALL
    -- (6) known polymorphic / audit side tables matching none of the above
    SELECT LOWER(t.TABLE_NAME), 'explicit'
      FROM information_schema.TABLES t
     WHERE t.TABLE_SCHEMA = DATABASE()
       AND t.TABLE_TYPE = 'BASE TABLE'
       AND LOWER(t.TABLE_NAME) IN (
             'metadata','metadata_reference','computable',
             'alert_binding','alert_generator_fifo',
             'raised_alert','raised_drl_alert','raised_lexicon_alert',
             'acquisition_duration_audit','dose_estimate_group',
             'anatomical_stage_detected','clinical_context','contrast_information',
             'iq_vote','form','log_organ_dose_conceptus_history',
             'petct_device_linkage','screenshot')
  ) u
  WHERE u.tname NOT IN ('study','serie')      -- roots: deleted last, explicitly
    -- >>> EXCLUSIONS: per-device / per-config tables that must survive a study wipe.
    -- >>> If a dry run shows a config table being targeted, add its name here.
    AND u.tname NOT IN ('dicom_equipment')
  GROUP BY u.tname;
END$$


-- ---------------------------------------------------------------------------
-- dw_audit_residue  (read-only)
-- Lists every target table that still holds rows. Run it AFTER a reset --
-- anything it returns is a leftover trace.
-- ---------------------------------------------------------------------------
DROP PROCEDURE IF EXISTS dw_audit_residue$$
CREATE PROCEDURE dw_audit_residue()
BEGIN
  DECLARE v_sql LONGTEXT;

  CALL dw_find_targets();
  SET SESSION group_concat_max_len = 4194304;

  SELECT GROUP_CONCAT(
           CONCAT("SELECT '", tname, "' AS table_name, '", reason,
                  "' AS matched_by, COUNT(*) AS rows_left FROM `", tname, "`")
           SEPARATOR ' UNION ALL ')
    INTO v_sql
    FROM dw_targets;

  SET @s = CONCAT(
    "SELECT * FROM ( ",
      "SELECT 'study' AS table_name, 'core' AS matched_by, COUNT(*) AS rows_left FROM `study` ",
      "UNION ALL SELECT 'serie', 'core', COUNT(*) FROM `serie` ",
      IFNULL(CONCAT('UNION ALL ', v_sql), ''),
    " ) r WHERE r.rows_left > 0 ORDER BY r.rows_left DESC, r.table_name");

  PREPARE st FROM @s; EXECUTE st; DEALLOCATE PREPARE st;
END$$


-- ---------------------------------------------------------------------------
-- dw_orphan_sweep  -- the backstop
-- For every FK whose child table is a target, delete child rows whose parent no
-- longer exists. Three passes, so grandchildren orphaned by pass 1 are caught by
-- pass 2. This is what clears dicom_message_data, dicom_raw_image_data and any
-- other child table that has no study/serie key of its own.
-- ---------------------------------------------------------------------------
DROP PROCEDURE IF EXISTS dw_orphan_sweep$$
CREATE PROCEDURE dw_orphan_sweep(IN p_dry_run TINYINT)
BEGIN
  DECLARE v_done  INT DEFAULT 0;
  DECLARE v_pass  INT DEFAULT 0;
  DECLARE v_child VARCHAR(64);
  DECLARE v_ccol  VARCHAR(64);
  DECLARE v_par   VARCHAR(64);
  DECLARE v_pcol  VARCHAR(64);
  DECLARE v_n     BIGINT DEFAULT 0;

  DECLARE cur CURSOR FOR
    SELECT LOWER(k.TABLE_NAME), k.COLUMN_NAME,
           LOWER(k.REFERENCED_TABLE_NAME), k.REFERENCED_COLUMN_NAME
      FROM information_schema.KEY_COLUMN_USAGE k
      JOIN dw_targets t ON t.tname = LOWER(k.TABLE_NAME)
     WHERE k.TABLE_SCHEMA = DATABASE()
       AND k.REFERENCED_TABLE_NAME IS NOT NULL;
  DECLARE CONTINUE HANDLER FOR NOT FOUND SET v_done = 1;

  CALL dw_find_targets();

  DROP TEMPORARY TABLE IF EXISTS dw_report;
  CREATE TEMPORARY TABLE dw_report (
    seq INT AUTO_INCREMENT PRIMARY KEY,
    phase VARCHAR(24), table_name VARCHAR(64), detail VARCHAR(200), rows_hit BIGINT
  );

  SET FOREIGN_KEY_CHECKS = 0;   -- an orphan may itself have children; order is arbitrary

  WHILE v_pass < 3 DO
    SET v_pass = v_pass + 1;
    SET v_done = 0;
    OPEN cur;
    sweep: LOOP
      FETCH cur INTO v_child, v_ccol, v_par, v_pcol;
      IF v_done = 1 THEN LEAVE sweep; END IF;

      IF p_dry_run = 1 THEN
        SET @s = CONCAT('SELECT COUNT(*) INTO @dw_n FROM `', v_child, '` c ',
                        'LEFT JOIN `', v_par, '` p ON c.`', v_ccol, '` = p.`', v_pcol, '` ',
                        'WHERE c.`', v_ccol, '` IS NOT NULL AND p.`', v_pcol, '` IS NULL');
        PREPARE st FROM @s; EXECUTE st; DEALLOCATE PREPARE st;
        SET v_n = @dw_n;
      ELSE
        SET @s = CONCAT('DELETE c FROM `', v_child, '` c ',
                        'LEFT JOIN `', v_par, '` p ON c.`', v_ccol, '` = p.`', v_pcol, '` ',
                        'WHERE c.`', v_ccol, '` IS NOT NULL AND p.`', v_pcol, '` IS NULL');
        PREPARE st FROM @s; EXECUTE st; SET v_n = ROW_COUNT(); DEALLOCATE PREPARE st;
      END IF;

      IF v_n > 0 THEN
        INSERT INTO dw_report (phase, table_name, detail, rows_hit)
        VALUES (CONCAT(IF(p_dry_run=1,'would-orphan-p','orphan-p'), v_pass), v_child,
                CONCAT(v_ccol, ' -> ', v_par, '.', v_pcol), v_n);
      END IF;
    END LOOP;
    CLOSE cur;
  END WHILE;

  SET FOREIGN_KEY_CHECKS = 1;

  SELECT * FROM dw_report ORDER BY seq;
END$$


-- ---------------------------------------------------------------------------
-- dw_reset_all
-- Wipe every study/serie/image and everything derived from them. Users, devices,
-- protocols, dicom_equipment and other configuration are left untouched.
-- ---------------------------------------------------------------------------
DROP PROCEDURE IF EXISTS dw_reset_all$$
CREATE PROCEDURE dw_reset_all(IN p_dry_run TINYINT)
BEGIN
  DECLARE v_done INT DEFAULT 0;
  DECLARE v_t    VARCHAR(64);
  DECLARE v_r    VARCHAR(32);
  DECLARE v_n    BIGINT DEFAULT 0;

  DECLARE cur CURSOR FOR SELECT tname, reason FROM dw_targets ORDER BY tname;
  DECLARE CONTINUE HANDLER FOR NOT FOUND SET v_done = 1;

  CALL dw_find_targets();

  DROP TEMPORARY TABLE IF EXISTS dw_report;
  CREATE TEMPORARY TABLE dw_report (
    seq INT AUTO_INCREMENT PRIMARY KEY,
    phase VARCHAR(24), table_name VARCHAR(64), detail VARCHAR(200), rows_hit BIGINT
  );

  SET FOREIGN_KEY_CHECKS = 0;

  OPEN cur;
  wipe: LOOP
    FETCH cur INTO v_t, v_r;
    IF v_done = 1 THEN LEAVE wipe; END IF;

    IF p_dry_run = 1 THEN
      SET @s = CONCAT('SELECT COUNT(*) INTO @dw_n FROM `', v_t, '`');
      PREPARE st FROM @s; EXECUTE st; DEALLOCATE PREPARE st;
      SET v_n = @dw_n;
    ELSE
      SET @s = CONCAT('DELETE FROM `', v_t, '`');
      PREPARE st FROM @s; EXECUTE st; SET v_n = ROW_COUNT(); DEALLOCATE PREPARE st;
    END IF;

    INSERT INTO dw_report (phase, table_name, detail, rows_hit)
    VALUES (IF(p_dry_run = 1, 'would-delete', 'deleted'), v_t, v_r, v_n);
  END LOOP;
  CLOSE cur;

  -- core tables last
  IF p_dry_run = 1 THEN
    SELECT COUNT(*) INTO v_n FROM serie;
    INSERT INTO dw_report (phase, table_name, detail, rows_hit) VALUES ('would-delete','serie','core',v_n);
    SELECT COUNT(*) INTO v_n FROM study;
    INSERT INTO dw_report (phase, table_name, detail, rows_hit) VALUES ('would-delete','study','core',v_n);
  ELSE
    DELETE FROM serie; SET v_n = ROW_COUNT();
    INSERT INTO dw_report (phase, table_name, detail, rows_hit) VALUES ('deleted','serie','core',v_n);
    DELETE FROM study; SET v_n = ROW_COUNT();
    INSERT INTO dw_report (phase, table_name, detail, rows_hit) VALUES ('deleted','study','core',v_n);
  END IF;

  SET FOREIGN_KEY_CHECKS = 1;

  SELECT * FROM dw_report WHERE rows_hit > 0 ORDER BY rows_hit DESC, table_name;
END$$


-- ---------------------------------------------------------------------------
-- dw_cleanup_study
-- Wipe one or more studies by STUDY_INSTANCE_UID.
--   p_study_uids: comma-separated, no spaces, no quotes
--                 e.g. '1.2.840.1.1,1.2.840.1.2'
-- Each target table's key column is resolved from information_schema, so tables
-- keyed by study_key, serie_key, image_key, a *_uid string, an arbitrarily named
-- FK column, or shared-PK inheritance are all handled without being listed.
-- ---------------------------------------------------------------------------
DROP PROCEDURE IF EXISTS dw_cleanup_study$$
CREATE PROCEDURE dw_cleanup_study(IN p_study_uids TEXT, IN p_dry_run TINYINT)
BEGIN
  DECLARE v_done    INT DEFAULT 0;
  DECLARE v_t       VARCHAR(64);
  DECLARE v_pred    VARCHAR(1024);
  DECLARE v_n       BIGINT DEFAULT 0;
  DECLARE v_uidlist VARCHAR(4096);

  DECLARE cur CURSOR FOR SELECT tname, pred FROM dw_plan ORDER BY seq;
  DECLARE CONTINUE HANDLER FOR NOT FOUND SET v_done = 1;

  CALL dw_find_targets();

  SET v_uidlist = CONCAT("'", REPLACE(p_study_uids, ',', "','"), "'");

  -- ---- resolve the id sets up front, before anything is deleted ----
  DROP TEMPORARY TABLE IF EXISTS dw_study_ids;
  CREATE TEMPORARY TABLE dw_study_ids (id BIGINT PRIMARY KEY);
  SET @s = CONCAT('INSERT INTO dw_study_ids SELECT id FROM `study` WHERE study_instance_uid IN (', v_uidlist, ')');
  PREPARE st FROM @s; EXECUTE st; DEALLOCATE PREPARE st;

  DROP TEMPORARY TABLE IF EXISTS dw_serie_ids;
  CREATE TEMPORARY TABLE dw_serie_ids (id BIGINT PRIMARY KEY);
  INSERT INTO dw_serie_ids SELECT id FROM serie WHERE study_key IN (SELECT id FROM dw_study_ids);

  DROP TEMPORARY TABLE IF EXISTS dw_serie_uids;
  CREATE TEMPORARY TABLE dw_serie_uids (uid VARCHAR(255));
  INSERT INTO dw_serie_uids
    SELECT s.series_instance_uid FROM serie s
     WHERE s.id IN (SELECT id FROM dw_serie_ids) AND s.series_instance_uid IS NOT NULL;

  DROP TEMPORARY TABLE IF EXISTS dw_image_ids;
  CREATE TEMPORARY TABLE dw_image_ids (id BIGINT PRIMARY KEY);
  SET @has_image = (SELECT COUNT(*) FROM information_schema.TABLES
                     WHERE TABLE_SCHEMA = DATABASE() AND LOWER(TABLE_NAME) = 'image');
  IF @has_image > 0 THEN
    SET @s = 'INSERT INTO dw_image_ids SELECT id FROM `image` WHERE serie_key IN (SELECT id FROM dw_serie_ids)';
    PREPARE st FROM @s; EXECUTE st; DEALLOCATE PREPARE st;
  END IF;

  -- ---- build the delete plan ----
  DROP TEMPORARY TABLE IF EXISTS dw_plan;
  CREATE TEMPORARY TABLE dw_plan (
    seq INT AUTO_INCREMENT PRIMARY KEY, tname VARCHAR(64), pred VARCHAR(1024)
  );

  -- (a) real FKs to study/serie/image -- uses the actual FK column name, whatever it is
  INSERT INTO dw_plan (tname, pred)
  SELECT LOWER(k.TABLE_NAME),
         CASE LOWER(k.REFERENCED_TABLE_NAME)
           WHEN 'study' THEN CONCAT('`', k.COLUMN_NAME, '` IN (SELECT id FROM dw_study_ids)')
           WHEN 'serie' THEN CONCAT('`', k.COLUMN_NAME, '` IN (SELECT id FROM dw_serie_ids)')
           WHEN 'image' THEN CONCAT('`', k.COLUMN_NAME, '` IN (SELECT id FROM dw_image_ids)')
         END
    FROM information_schema.KEY_COLUMN_USAGE k
   WHERE k.TABLE_SCHEMA = DATABASE()
     AND LOWER(k.REFERENCED_TABLE_NAME) IN ('study','serie','image')
     AND LOWER(k.REFERENCED_COLUMN_NAME) = 'id'
     AND LOWER(k.TABLE_NAME) NOT IN ('study','serie');

  -- (b) conventional key columns with no DB-level FK
  INSERT INTO dw_plan (tname, pred)
  SELECT t.tname,
         CASE LOWER(c.COLUMN_NAME)
           WHEN 'study_key'            THEN '`study_key` IN (SELECT id FROM dw_study_ids)'
           WHEN 'triggering_study_key' THEN '`triggering_study_key` IN (SELECT id FROM dw_study_ids)'
           WHEN 'study_id_ct'          THEN '`study_id_ct` IN (SELECT id FROM dw_study_ids)'
           WHEN 'study_id_nm'          THEN '`study_id_nm` IN (SELECT id FROM dw_study_ids)'
           WHEN 'serie_key'            THEN '`serie_key` IN (SELECT id FROM dw_serie_ids)'
           WHEN 'series_key'           THEN '`series_key` IN (SELECT id FROM dw_serie_ids)'
           WHEN 'triggering_serie_key' THEN '`triggering_serie_key` IN (SELECT id FROM dw_serie_ids)'
           WHEN 'image_key'            THEN '`image_key` IN (SELECT id FROM dw_image_ids)'
           WHEN 'image_id'             THEN '`image_id` IN (SELECT id FROM dw_image_ids)'
           WHEN 'study_instance_uid'   THEN CONCAT('`study_instance_uid` IN (', v_uidlist, ')')
           WHEN 'series_instance_uid'  THEN '`series_instance_uid` IN (SELECT uid FROM dw_serie_uids)'
         END
    FROM dw_targets t
    JOIN information_schema.COLUMNS c
      ON c.TABLE_SCHEMA = DATABASE() AND LOWER(c.TABLE_NAME) = t.tname
   WHERE LOWER(c.COLUMN_NAME) IN (
           'study_key','triggering_study_key','study_id_ct','study_id_nm',
           'serie_key','series_key','triggering_serie_key',
           'image_key','image_id','study_instance_uid','series_instance_uid');

  -- (c) JPA joined-inheritance subtypes: PK `id` is shared with the parent row and
  --     is NOT auto_increment -- that is how they are told apart from normal tables.
  --     dicom_* excluded: dicom_series ends in "_series" but is UID-keyed, handled in (b).
  INSERT INTO dw_plan (tname, pred)
  SELECT t.tname,
         CASE
           WHEN t.tname REGEXP '_study$'          THEN '`id` IN (SELECT id FROM dw_study_ids)'
           WHEN t.tname REGEXP '_(serie|series)$' THEN '`id` IN (SELECT id FROM dw_serie_ids)'
           WHEN t.tname REGEXP '_image$'          THEN '`id` IN (SELECT id FROM dw_image_ids)'
         END
    FROM dw_targets t
    JOIN information_schema.COLUMNS c
      ON c.TABLE_SCHEMA = DATABASE() AND LOWER(c.TABLE_NAME) = t.tname
     AND LOWER(c.COLUMN_NAME) = 'id'
     AND c.EXTRA NOT LIKE '%auto_increment%'
   WHERE t.tname REGEXP '_(study|serie|series|image)$'
     AND t.tname NOT LIKE 'dicom%';

  -- (d) polymorphic metadata side table
  INSERT INTO dw_plan (tname, pred)
  SELECT 'metadata', '`linked_entity_id` IN (SELECT id FROM dw_serie_ids)'
    FROM information_schema.COLUMNS c
   WHERE c.TABLE_SCHEMA = DATABASE() AND LOWER(c.TABLE_NAME) = 'metadata'
     AND LOWER(c.COLUMN_NAME) = 'linked_entity_id';

  DROP TEMPORARY TABLE IF EXISTS dw_report;
  CREATE TEMPORARY TABLE dw_report (
    seq INT AUTO_INCREMENT PRIMARY KEY,
    phase VARCHAR(24), table_name VARCHAR(64), detail VARCHAR(200), rows_hit BIGINT
  );

  SET FOREIGN_KEY_CHECKS = 0;

  OPEN cur;
  wipe: LOOP
    FETCH cur INTO v_t, v_pred;
    IF v_done = 1 THEN LEAVE wipe; END IF;
    IF v_pred IS NOT NULL THEN
      IF p_dry_run = 1 THEN
        SET @s = CONCAT('SELECT COUNT(*) INTO @dw_n FROM `', v_t, '` WHERE ', v_pred);
        PREPARE st FROM @s; EXECUTE st; DEALLOCATE PREPARE st;
        SET v_n = @dw_n;
      ELSE
        SET @s = CONCAT('DELETE FROM `', v_t, '` WHERE ', v_pred);
        PREPARE st FROM @s; EXECUTE st; SET v_n = ROW_COUNT(); DEALLOCATE PREPARE st;
      END IF;
      IF v_n > 0 THEN
        INSERT INTO dw_report (phase, table_name, detail, rows_hit)
        VALUES (IF(p_dry_run = 1,'would-delete','deleted'), v_t, LEFT(v_pred,200), v_n);
      END IF;
    END IF;
  END LOOP;
  CLOSE cur;

  -- core tables last
  IF p_dry_run = 1 THEN
    SELECT COUNT(*) INTO v_n FROM serie WHERE id IN (SELECT id FROM dw_serie_ids);
    INSERT INTO dw_report (phase, table_name, detail, rows_hit) VALUES ('would-delete','serie','core',v_n);
    SELECT COUNT(*) INTO v_n FROM study WHERE id IN (SELECT id FROM dw_study_ids);
    INSERT INTO dw_report (phase, table_name, detail, rows_hit) VALUES ('would-delete','study','core',v_n);
  ELSE
    DELETE FROM serie WHERE id IN (SELECT id FROM dw_serie_ids); SET v_n = ROW_COUNT();
    INSERT INTO dw_report (phase, table_name, detail, rows_hit) VALUES ('deleted','serie','core',v_n);
    DELETE FROM study WHERE id IN (SELECT id FROM dw_study_ids); SET v_n = ROW_COUNT();
    INSERT INTO dw_report (phase, table_name, detail, rows_hit) VALUES ('deleted','study','core',v_n);
  END IF;

  SET FOREIGN_KEY_CHECKS = 1;

  SELECT * FROM dw_report ORDER BY rows_hit DESC, table_name;
  SELECT CONCAT('Next: CALL dw_orphan_sweep(', p_dry_run,
                ');  -- clears *_data and other children with no study/serie key') AS next_step;
END$$

DELIMITER ;
