# Dicom Insight

Local FastAPI utility for indexing, querying, inspecting, previewing, comparing, and troubleshooting DICOM files. It binds to `127.0.0.1` and has no telemetry or upload feature.

> **Not for diagnostic use.** This is a developer and test utility. Treat its SQLite database and exports as sensitive, because they contain DICOM metadata.

## What it provides

- Recursive metadata-only indexing (`stop_before_pixels=True`) of `.dcm`, `.dicom`, `.ima`, extensionless files, and vendor-specific files with a valid DICOM preamble (for example `.SCDC.1` and `.CTDC.27`).
- SQLite index of common patient/study/series/instance fields and a recursively flattened complete tag table (including private tags and sequence paths).
- Free-text and structured search: tags by keyword or group/element, common metadata, date range, missing tags, parse failures, and duplicate SOP Instance UIDs.
- Study → series → instance browser, DICOM tag explorer, CSV/JSON exports, and two-file tag comparison.
- Dataset preparation: filter valid indexed instances by query, modality, date, and tag conditions, preview the match count, and copy them to a new folder with the source folder structure preserved.
- Lazy pixel preview as a PNG, including rescale, windowing, MONOCHROME1 inversion, and a useful compressed-transfer-syntax error.
- Safe external viewer integration and a local, opt-in Claude CLI endpoint for generating reviewable DICOM analysis scripts.

## Architecture

```text
Browser UI (Jinja + vanilla JS)
          │ REST API on 127.0.0.1
FastAPI routes ── services (index/search/preview/compare/viewer/Claude CLI)
          │
      SQLite (files, flattened tags, settings, index jobs)
          │
     Local DICOM folders
```

The indexer runs in a background thread, records each unreadable candidate as an error, and continues. It avoids loading pixel data while indexing. The preview endpoint is the only component that calls `pixel_array`.

## Windows installation

```powershell
cd "C:\path\to\Dicom Insight"
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```

Or double-click `run.bat`. Open <http://127.0.0.1:8000>, use **Settings** to enter a local DICOM root, then click **Save and index folder**.

On macOS/Linux, use `./run.sh`. On Windows, the database defaults to `%LOCALAPPDATA%\DICOM Insight Explorer\dicom_insight.db` rather than the project folder, avoiding OneDrive sync locks during background indexing. Set `DICOM_INSIGHT_DATABASE` to override it. See `.env.example`.

## Query examples

| Need | Search box query |
| --- | --- |
| All CT | `modality:CT` |
| Patient ID containing text | `PatientID contains 123` |
| Protocol contains abdomen | `ProtocolName contains abdomen` |
| Attribute exists | `tag:0018,9345 exists` or `tag:CTDIvol exists` |
| Missing accession | `missing:AccessionNumber` |
| Parse errors | `errors:true` |
| Duplicate instances | `duplicate:SOPInstanceUID` |

Use Advanced search for a date range, exact match, starts-with, missing tag, parse-error-only, and duplicate-SOP filters. Search results are paginated and exports are intentionally capped at 250 results per request for browser safety.

Search presets fill common CT dose, pixel pipeline, series QA, MR protocol, vendor triage, and data-quality criteria in the query builder. Search results can be selected for a bulk edit of selected descriptive fields in the local index. Bulk edits do not modify source DICOM files, and re-indexing restores indexed values from those files.

Use **Prepare dataset** to create a filtered local copy. Every condition is combined with AND. The output folder must be new and outside the indexed root; the tool refuses to overwrite an existing folder, copies only valid indexed files, preserves their relative folder structure, and verifies each copied file against its indexed SHA-256 hash. Source files are never modified. Selections are limited to 20,000 files per copy.

The instance page and search-results page also provide source DICOM tag operations: **Set** (add when absent or update when present), strict **Add**, strict **Update**, and **Remove**, on one instance or up to 100 selected instances. Each operation preflights the whole selection, validates the standard dictionary VR, checks the indexed file hash, stores a verified original backup under the local application data directory outside the DICOM root, writes through same-folder temporary files, verifies pixel bytes and transfer syntax, then refreshes the index. The editor deliberately excludes private tags, sequences, file-meta/group-length tags, pixel-data elements, identity UIDs, and ambiguous VRs. Restore the latest edit from the same browser session using its backup button. Keep independent backups of irreplaceable studies; this developer utility is not a substitute for a validated clinical DICOM editor.

## Claude CLI script generation

This is intentionally disabled by default. It **does not upload or pass a DICOM file, pixel data, file path, PatientName, PatientID, birth date, study date, or accession number**. If you separately enable *Permit selected non-PHI technical metadata*, the prompt can contain only modality, manufacturer, SOP Class UID, rows, and columns.

1. Install and authenticate Claude CLI according to your organisation’s policy.
2. In Settings, enable **Claude CLI script generation** and set the executable path if `claude` is not on `PATH`.
3. Open an instance and request a script. The result is text only; review it before saving or running it.

The application calls the CLI as `claude -p <prompt>` with `shell=False`. Enabling or using Claude CLI can cause the CLI to contact an external service; do not enable it for PHI without explicit approval. For fully local operation, leave it disabled.

## External viewer

In Settings, enable the viewer and configure an existing executable plus an argument template such as `{file}`, `--open {file}`, or `{folder}`. Both target paths are validated and the executable is started with an argument list, never a shell command.

## Tests

```powershell
pytest -q
```

The test suite creates a tiny synthetic DICOM instance and covers extraction, PNG preview, tag comparison, and tag/date search.

## Future enhancements

- Optional folder watching with `watchdog` and thumbnail caching.
- DICOM C-STORE listener module (disabled by default), with AE title, port, and receive-folder settings.
- Query presets, richer multi-frame/cine controls, and export of compare results.
- Authentication only if the app is deliberately deployed beyond loopback (not recommended for PHI).
