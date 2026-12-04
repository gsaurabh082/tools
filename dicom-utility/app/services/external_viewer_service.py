from __future__ import annotations

import os
import shlex
import subprocess
from pathlib import Path


def open_external_viewer(file_path: str, settings: dict[str, str]) -> None:
    if settings.get("external_viewer_enabled", "false").lower() != "true": raise ValueError("External viewer support is disabled in Settings.")
    executable = Path(settings.get("external_viewer_path", ""))
    target = Path(file_path)
    if not executable.is_file(): raise ValueError("Configured viewer executable was not found.")
    if not target.is_file(): raise ValueError("The DICOM file no longer exists.")
    template = settings.get("external_viewer_args", "{file}").strip() or "{file}"
    if any(token not in {"{file}", "{folder}"} for token in [part for part in template.split() if part.startswith("{") and part.endswith("}")]):
        raise ValueError("Arguments template can only use {file} and {folder} placeholders.")
    arguments = shlex.split(template, posix=True)
    arguments = [argument.replace("{file}", str(target)).replace("{folder}", str(target.parent)) for argument in arguments]
    subprocess.Popen([str(executable), *arguments], shell=False, close_fds=True)


def open_containing_folder(file_path: str) -> None:
    target = Path(file_path)
    if not target.is_file(): raise ValueError("The DICOM file no longer exists.")
    if os.name == "nt": subprocess.Popen(["explorer.exe", "/select,", str(target)], shell=False)
    else: subprocess.Popen(["xdg-open", str(target.parent)], shell=False)
