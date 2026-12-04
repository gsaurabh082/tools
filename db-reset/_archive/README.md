# DoseWatch DB reset / cleanup

## Why the old scripts left traces

`reset_studies.sql`, `reset_studies-dl.sql` and `Cleanup_Test_Study.sql` delete from a
**hard-coded list of tables**, written by hand from the migration files. Anything not on
that list survives:

- child tables added by migrations written after the list was made
- `*_data` tables hanging off the DICOM queue (`dicom_message_data`, `dicom_raw_image_data`) —
  they key off `dicom_message.id`, not off any study/serie key, so no UID filter finds them
- JPA joined-inheritance subtype rows whose parent got deleted (shared PK, no DB-level FK)
- polymorphic side tables (`metadata`) keyed by `linked_entity_id` + class name
- `Cleanup_Test_Study.sql` in particular never touched `metadata`, `dicom_message_data`,
  `dicom_raw_image_data`, `dicom_association`, `us_serie`, `mr_serie`, or the `*_study_alert`
  tables at all

A list can't keep up with the schema. The replacement doesn't use one.

## Replacement

**`dw_cleanup_install.sql`** — installs 5 stored procedures that read `information_schema`
at run time and clean whatever tables actually exist.

```bash
mysql -u <user> -p <db> < dw_cleanup_install.sql
```

Then, in a session:

```sql
START TRANSACTION;

CALL dw_reset_all(1);      -- DRY RUN: prints every table it would clear + row counts
CALL dw_reset_all(0);      -- do it
CALL dw_orphan_sweep(0);   -- backstop: rows whose parent no longer exists
CALL dw_audit_residue();   -- must come back EMPTY

COMMIT;   -- or ROLLBACK;
```

Single study instead of the whole DB:

```sql
START TRANSACTION;
CALL dw_cleanup_study('1.2.840.113619.2.55.3.xxxx', 1);   -- dry run
CALL dw_cleanup_study('1.2.840.113619.2.55.3.xxxx', 0);
CALL dw_orphan_sweep(0);
CALL dw_audit_residue();
COMMIT;
```

Multiple UIDs: `CALL dw_cleanup_study('uid1,uid2,uid3', 0);` — comma-separated, no spaces.

### The procedures

| Procedure | Does |
|---|---|
| `dw_find_targets()` | Internal. Builds temp table `dw_targets` — the list of tables holding study/serie data, discovered 6 different ways (FK depth 1–3, key-column names, naming convention, explicit set). |
| `dw_audit_residue()` | **Read-only.** Every target table that still has rows. Run after a reset; empty result = clean. |
| `dw_reset_all(dry)` | Wipes all studies. Leaves users, devices, protocols, `dicom_equipment`, config. |
| `dw_cleanup_study(uids, dry)` | Wipes specific studies by `STUDY_INSTANCE_UID`. Resolves each table's key column dynamically. |
| `dw_orphan_sweep(dry)` | For every FK into a target table, deletes children whose parent is gone. 3 passes. This is what finally clears `*_data` and anything else with no study/serie key. |

`dry` = `1` counts only, `0` deletes. Nothing commits on its own.

## How the discovery works

A table is treated as study/serie data if **any one** of these holds:

1. it has a foreign key to `study` or `serie`
2. …or to a table that has one (`ct_image` → `image` → `serie`)
3. …or one level deeper again
4. it has a column named `study_key`, `serie_key`, `series_key`, `image_key`,
   `triggering_study_key`, `triggering_serie_key`, `study_id_ct`, `study_id_nm`,
   `study_instance_uid`, `series_instance_uid`, or `sop_instance_uid`
5. its name matches `<prefix>_serie|series|study|image[_suffix]` or starts with `dicom_`
6. it is one of the known polymorphic/audit tables (`metadata`, `computable`, `raised_*`, …)

Minus an exclusion list, currently just `dicom_equipment` (per-AE device config — wiping it
would break AE definitions unrelated to which studies exist).

**If a dry run shows a config table being targeted, add it to the exclusion list** — it's a
single `NOT IN (...)` near the end of `dw_find_targets`, marked with `>>>`.

For a single-study cleanup, joined-inheritance subtypes are identified by having an `id`
column that is **not** `AUTO_INCREMENT` — that's what distinguishes `ct_study` (shares
`study.id`) from a table with its own identity.

## If CREATE PROCEDURE is blocked

`dw_generate_plain_deletes.sql` deletes nothing — it prints a flat DELETE script matched to
your schema:

```bash
mysql -N -B -u <user> -p <db> < dw_generate_plain_deletes.sql > reset_generated.sql
less reset_generated.sql          # review
mysql -u <user> -p <db> < reset_generated.sql
```

Block 1 = full reset, Block 2 (commented out) = single study by UID.

## Known limits

- `dw_orphan_sweep` deletes *any* orphan in a target table, including pre-existing broken
  rows unrelated to your test data. That data was already dangling, but dry-run first.
- Detector (5) is a naming heuristic. It's why the dry run exists.
- If a procedure errors mid-run, `FOREIGN_KEY_CHECKS` is left at `0` for that session.
  Reconnect, or `SET FOREIGN_KEY_CHECKS = 1;`.
- Deletes don't reset `AUTO_INCREMENT`. If you want ids to restart at 1 after a full reset:
  `ALTER TABLE study AUTO_INCREMENT = 1;` per table (or use `TRUNCATE` with FK checks off).
- Untested against a live instance — I had no DB to run it on. Dry-run every step.

## Old scripts

Kept for reference, marked deprecated in their headers. Don't run them expecting a clean DB.
