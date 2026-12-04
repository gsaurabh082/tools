# DICOM scan reports

Web tool (launched from DevHub as **DICOM Scan Reports**) plus the original command-line scripts.

**Tool:** `py -3 -m uvicorn scanweb.main:app --host 127.0.0.1 --port 0`, or launch it from DevHub.
- *Scan a folder*: per-study acquisition-duration tag availability and a roll-up by scanner (manufacturer / model / modality).
  Reads DICOM headers only. Writes nothing into your folders unless you tick "Also save report files".
- *Find a study*: which folder holds a StudyInstanceUID (searches the first 1 MB of every file, any extension).
- *Recent*: finished scans are kept in `.scanweb/` so they can be reopened.
- Exports: series CSV, scanner-tag CSV, scanner report Markdown, full JSON.

**Scripts (unchanged usage):** `dicom_acquisition_duration_report.py <root>`,
`dicom_category_insight_report.py <root> <out>`, `scan_dicom_tags.py`, `find_study_folder.bat|sh`.
The web tool imports the first two, so both stay in sync.

**Tests:** `py -3 -m unittest discover -s tests` (synthetic DICOM files; no patient data).
