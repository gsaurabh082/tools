from __future__ import annotations

import os
from pathlib import Path

APP_ROOT = Path(__file__).resolve().parent.parent
# Keep the live SQLite database outside a synced source folder by default. OneDrive
# can briefly lock database and journal files while syncing, which is especially
# disruptive during background indexing. Override with DICOM_INSIGHT_DATABASE.
APP_DATA_DIR = Path(os.getenv("LOCALAPPDATA", APP_ROOT / ".local-data")) / "DICOM Insight Explorer"
DATABASE_PATH = Path(os.getenv("DICOM_INSIGHT_DATABASE", APP_DATA_DIR / "dicom_insight.db")).resolve()
DEFAULT_SETTINGS = {
    "dicom_root": "",
    "mask_patient_name": "true",
    "mask_patient_id": "true",
    "external_viewer_enabled": "false",
    "external_viewer_path": "",
    "external_viewer_args": "{file}",
    "claude_enabled": "false",
    "claude_path": "claude",
    "claude_allow_metadata": "false",
}
