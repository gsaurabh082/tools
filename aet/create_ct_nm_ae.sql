-- ============================================================================
-- AE (Application Entity) setup script — CT "ct" (Discovery IQ) & NM "nm" (Revolution Maxima)
-- Target: serphydose DB (MariaDB), any DoseWatch install (2025.2.1 schema)
-- Source: CTAET.pdf / NMAET.pdf (Maintenance > AE details export, id=1 and id=2)
--
-- Idempotent: every INSERT is guarded by "WHERE NOT EXISTS (... ae WHERE AET = '...')",
-- so re-running this script on a server that already has 'ct'/'nm' configured is a no-op.
--
-- Portable by design: FACILITY_KEY and the TRANSLATOR_KEY lookups resolve by CODE
-- (FACILITY.CODE = 'DEFAULT_FACILITY', TRANSLATOR.CODE = '...'), not by hardcoded numeric
-- IDs — those reference tables are seeded identically on every DoseWatch install via Flyway,
-- but their PK values are not guaranteed to match this source server's PKs.
--
-- KNOWN GAPS — the AE details export doesn't expose these, review before/after running:
--   * IP / PORT: left NULL. Both AEs have "Q/R on Device" unchecked in the source export,
--     so DoseWatch doesn't need outbound connectivity to them (it just matches inbound
--     DICOM traffic by AE Title) — NULL is consistent with that. Fill in if Q/R is enabled later.
--   * INTEGRATION_MODE_KEY on PROCESSING_CLASS: left NULL. The AE-level "Integration Mode"
--     shown in the UI ("Images + RDSR + Dose Report..." for CT, "None" for NM) maps to a row
--     in INTEGRATION_MODE, but I didn't have the exact seed CODE/NAME string in front of me to
--     resolve it portably — set it via Administration > AE config after running this script,
--     or tell me the exact value and I'll fold it in.
--   * DEVICE_KEY, DOMAIN_KEY, SDM_KEY, DEPARTMENT_KEY, RIS_AE_KEY, PACS_AE_KEY, STATION_NAME,
--     PERFORMED_AE_TITLE, RETRIEVE_AE_TITLE, ALTERNATE_AET: all blank/unset in both exports,
--     left NULL (all nullable in the schema).
-- ============================================================================


-- ----------------------------------------------------------------------------
-- 1) CT — AET 'ct' (General Electric Discovery IQ)
--    RAW -> RAW_CT_GENERIC_2 (manual override; system default would be RAW_CT_GENERIC)
--    SR  -> SR_997_CT_GENERIC_REVO (manual override; system default would be SR_997_CT_GENERIC)
--    Image translators left unset (---) -> falls back to computed default (IMG_GE_DIQ_HYB_OCR)
--    Merge split MPPS: unchecked
-- ----------------------------------------------------------------------------

INSERT INTO PROCESSING_CLASS
    (PRIMARY_DATA_TYPE, PRIMARY_TRANSLATOR_KEY, PRIMARY_IMAGE_TRANSLATOR_KEY,
     SECONDARY_DATA_TYPE, SECONDARY_TRANSLATOR_KEY, SECONDARY_IMAGE_TRANSLATOR_KEY,
     TERTIARY_DATA_TYPE, TERTIARY_TRANSLATOR_KEY, TERTIARY_IMAGE_TRANSLATOR_KEY,
     SCREENSHOT_TRANSLATOR_KEY, MPPS_SERIES_DUPLICATE_REMOVAL, INTEGRATION_MODE_KEY)
SELECT
    'RAW', (SELECT ID FROM TRANSLATOR WHERE CODE = 'RAW_CT_GENERIC_2'), NULL,
    'SR', (SELECT ID FROM TRANSLATOR WHERE CODE = 'SR_997_CT_GENERIC_REVO'), NULL,
    NULL, NULL, NULL,
    NULL, 0, NULL
FROM DUAL
WHERE NOT EXISTS (SELECT 1 FROM ae WHERE AET = 'ct' AND COALESCE(DELETED, 0) = 0);

INSERT INTO ae
    (PERFORMED_AE_TITLE, STATION_NAME, AET, RETRIEVE_AE_TITLE, ALTERNATE_AET, NAME,
     IP, PORT, DEVICE_TYPE, SOFTWARE_VERSION, TIMEZONE, DELETED,
     MODALITY_WORKLIST_ENABLED, QUERY_RETRIEVE_CAPABLE, SKIN_DOSE_MAP_ENABLED, OIQ_ENABLED,
     IVRLE_TS_FORCED, DMWL_QUERY_FREQUENCY_IN_MIN, QR_ADVANCED_OPERATION_DELAY, EMAIL_DELAY_IN_S,
     PATIENT_HEAD_POSITION_X, PATIENT_HEAD_POSITION_Z, IGNORED_SR_NUMBERS,
     SDM_KEY, FACILITY_KEY, DEPARTMENT_KEY, DOMAIN_KEY, DEVICE_KEY, AE_TABLE_KEY,
     PROCESSING_CLASS_KEY, RIS_AE_KEY, pacs_ae_key, cmove_dest_aet, scu_aet,
     pacs_retry_delay_in_s, pacs_max_retry_number, DT_CREATED, DT_LAST_UPDATE)
SELECT
    NULL, NULL, 'ct', NULL, NULL, 'ct',
    NULL, NULL, 'CT', NULL, 'Asia/Calcutta', 0,
    0, 0, 0, 0,
    0, NULL, NULL, NULL,
    NULL, NULL, NULL,
    NULL, (SELECT ID FROM FACILITY WHERE CODE = 'DEFAULT_FACILITY'), NULL, NULL, NULL, NULL,
    LAST_INSERT_ID(), NULL, NULL, NULL, NULL,
    NULL, NULL, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP
FROM DUAL
WHERE NOT EXISTS (SELECT 1 FROM ae WHERE AET = 'ct' AND COALESCE(DELETED, 0) = 0);


-- ----------------------------------------------------------------------------
-- 2) NM — AET 'nm' (General Electric Revolution Maxima)
--    RAW -> RAW_PT_GENERIC (there is NO system default for this data type/device combo per
--           the export ("Default translator: N/A") -- without this override RAW would not
--           resolve to any translator at all on this device)
--    RAW image -> IMG_NM_GENERIC (matches what the system default would also be)
--    SR translator left unset (---) -> falls back to computed default (SR_990_PT_GENERIC)
--    Merge split MPPS: unchecked
-- ----------------------------------------------------------------------------

INSERT INTO PROCESSING_CLASS
    (PRIMARY_DATA_TYPE, PRIMARY_TRANSLATOR_KEY, PRIMARY_IMAGE_TRANSLATOR_KEY,
     SECONDARY_DATA_TYPE, SECONDARY_TRANSLATOR_KEY, SECONDARY_IMAGE_TRANSLATOR_KEY,
     TERTIARY_DATA_TYPE, TERTIARY_TRANSLATOR_KEY, TERTIARY_IMAGE_TRANSLATOR_KEY,
     SCREENSHOT_TRANSLATOR_KEY, MPPS_SERIES_DUPLICATE_REMOVAL, INTEGRATION_MODE_KEY)
SELECT
    'RAW', (SELECT ID FROM TRANSLATOR WHERE CODE = 'RAW_PT_GENERIC'),
           (SELECT ID FROM TRANSLATOR WHERE CODE = 'IMG_NM_GENERIC'),
    'SR', NULL, NULL,
    NULL, NULL, NULL,
    NULL, 0, NULL
FROM DUAL
WHERE NOT EXISTS (SELECT 1 FROM ae WHERE AET = 'nm' AND COALESCE(DELETED, 0) = 0);

INSERT INTO ae
    (PERFORMED_AE_TITLE, STATION_NAME, AET, RETRIEVE_AE_TITLE, ALTERNATE_AET, NAME,
     IP, PORT, DEVICE_TYPE, SOFTWARE_VERSION, TIMEZONE, DELETED,
     MODALITY_WORKLIST_ENABLED, QUERY_RETRIEVE_CAPABLE, SKIN_DOSE_MAP_ENABLED, OIQ_ENABLED,
     IVRLE_TS_FORCED, DMWL_QUERY_FREQUENCY_IN_MIN, QR_ADVANCED_OPERATION_DELAY, EMAIL_DELAY_IN_S,
     PATIENT_HEAD_POSITION_X, PATIENT_HEAD_POSITION_Z, IGNORED_SR_NUMBERS,
     SDM_KEY, FACILITY_KEY, DEPARTMENT_KEY, DOMAIN_KEY, DEVICE_KEY, AE_TABLE_KEY,
     PROCESSING_CLASS_KEY, RIS_AE_KEY, pacs_ae_key, cmove_dest_aet, scu_aet,
     pacs_retry_delay_in_s, pacs_max_retry_number, DT_CREATED, DT_LAST_UPDATE)
SELECT
    NULL, NULL, 'nm', NULL, NULL, 'nm',
    NULL, NULL, 'NM', NULL, 'Asia/Calcutta', 0,
    0, 0, 0, 0,
    0, NULL, NULL, NULL,
    NULL, NULL, NULL,
    NULL, (SELECT ID FROM FACILITY WHERE CODE = 'DEFAULT_FACILITY'), NULL, NULL, NULL, NULL,
    LAST_INSERT_ID(), NULL, NULL, NULL, NULL,
    NULL, NULL, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP
FROM DUAL
WHERE NOT EXISTS (SELECT 1 FROM ae WHERE AET = 'nm' AND COALESCE(DELETED, 0) = 0);


-- ----------------------------------------------------------------------------
-- Verify
-- ----------------------------------------------------------------------------
SELECT a.AET, a.NAME, a.DEVICE_TYPE, a.FACILITY_KEY, a.PROCESSING_CLASS_KEY,
       pc.PRIMARY_DATA_TYPE, tp.CODE AS primary_translator, tpi.CODE AS primary_image_translator,
       pc.SECONDARY_DATA_TYPE, ts.CODE AS secondary_translator
FROM ae a
LEFT JOIN PROCESSING_CLASS pc ON pc.ID = a.PROCESSING_CLASS_KEY
LEFT JOIN TRANSLATOR tp ON tp.ID = pc.PRIMARY_TRANSLATOR_KEY
LEFT JOIN TRANSLATOR tpi ON tpi.ID = pc.PRIMARY_IMAGE_TRANSLATOR_KEY
LEFT JOIN TRANSLATOR ts ON ts.ID = pc.SECONDARY_TRANSLATOR_KEY
WHERE a.AET IN ('ct', 'nm') AND COALESCE(a.DELETED, 0) = 0;
