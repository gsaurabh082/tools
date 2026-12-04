from __future__ import annotations

import subprocess

from ..models import DicomFile


def generate_script(request: str, files: list[DicomFile], include_metadata: bool, settings: dict[str, str]) -> str:
    if settings.get("claude_enabled", "false").lower() != "true":
        raise ValueError("Claude CLI integration is disabled. Enable it explicitly in Settings after reviewing your organisation's PHI policy.")
    if include_metadata and settings.get("claude_allow_metadata", "false").lower() != "true":
        raise ValueError("Metadata sharing is disabled in Settings. No DICOM metadata has been sent.")
    context = "No DICOM metadata was included."
    if include_metadata:
        # Deliberately exclude names, IDs, dates, accessions, file paths, and pixel data.
        context = "Selected non-PHI technical metadata:\n" + "\n".join(
            f"- modality={f.modality}; manufacturer={f.manufacturer}; SOPClassUID={f.sop_class_uid}; rows={f.rows}; columns={f.columns}" for f in files
        )
    prompt = f"""Generate one safe, standalone Python 3.11 script using pydicom for this local DICOM investigation request: {request}

{context}

Requirements: operate only on local input paths passed as command-line arguments; never upload data or use network APIs; use stop_before_pixels=True unless pixels are required; avoid printing PatientName, PatientID, birth date, accession, or file path by default; report parse errors per file and continue; include argparse and a short usage comment. Return only the Python source code, no Markdown fences."""
    executable = settings.get("claude_path", "claude").strip() or "claude"
    try:
        result = subprocess.run([executable, "-p", prompt], text=True, capture_output=True, timeout=120, shell=False, check=False)
    except FileNotFoundError as exc:
        raise ValueError("Claude CLI executable was not found. Install it, or set its full path in Settings.") from exc
    except subprocess.TimeoutExpired as exc:
        raise ValueError("Claude CLI timed out after two minutes.") from exc
    if result.returncode != 0:
        raise ValueError((result.stderr or "Claude CLI failed without an error message.")[-2000:])
    return result.stdout.strip()
