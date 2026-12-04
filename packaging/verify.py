"""Verify native extraction, payload integrity and isolated Python app imports."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import struct
import subprocess
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parent.parent
BUILD = ROOT / "packaging/build"


def runtime():
    python = BUILD / "runtime/python/python.exe"
    projects = {
        "hub": "hub", "db": "db_web", "Jira": "fastapi_app",
        "gitlab": "app.main", "Jenkins": "app.main",
        "dicom-send": "dicom_send_web", "dicomScan": "scanweb.main",
        "dicom-utility": "app.main", "DWTrace": "app.main",
        "DWInstaller": "app", "win-tool": "app", "git-sync": "git_sync_web",
        "rdp": "rdp_manager_app", "daily-activity-tracker": "activity_server",
        "kb/dosewatch-quickfind": "backend.main",
    }
    with tempfile.TemporaryDirectory(prefix="import-check-", dir=BUILD) as temp:
        for project, module in projects.items():
            env = dict(os.environ, USERPROFILE=temp, HOME=temp, LOCALAPPDATA=temp)
            env["PYTHONPATH"] = str(BUILD / "runtime/packages" / project.replace("/", "__"))
            env["PYTHONDONTWRITEBYTECODE"] = "1"
            subprocess.run([str(python), "-c", f"import importlib; importlib.import_module({module!r})"], cwd=ROOT / project, env=env, check=True, timeout=60)
            print("Import passed:", project, flush=True)


def extraction():
    # Exercise the actual native installer's offset stream and path validation.
    stub = BUILD / "Setup-stub.exe"
    with tempfile.TemporaryDirectory(prefix="native-check-", dir=BUILD) as temp:
        root = Path(temp)
        payload = root / "fixture.zip"
        with zipfile.ZipFile(payload, "w", zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("nested folder/Unicode-\u0394.txt", "complete workspace")
            archive.writestr(".hidden", "included")
            archive.writestr("outside-core.txt", "identical copy")
            archive.writestr("devhub-payload-aliases.json", json.dumps({"hub/copied.txt": "outside-core.txt", "nested folder/copy.txt": "outside-core.txt"}))
        exe = root / "Fixture.exe"
        data = payload.read_bytes()
        exe.write_bytes(stub.read_bytes() + data + struct.pack("<Q8s", len(data), b"DEVHUB01"))
        target = root / "custom destination with spaces"
        subprocess.run([str(exe), "--extract", str(target)], check=True, timeout=30)
        assert (target / "nested folder/Unicode-\u0394.txt").read_text() == "complete workspace"
        assert (target / ".hidden").read_text() == "included"
        assert (target / "nested folder/copy.txt").read_text() == "identical copy"
        subprocess.run([str(exe), "--extract-core", str(root / "core")], check=True, timeout=30)
        assert (root / "core/hub/copied.txt").read_text() == "identical copy"
        assert not (root / "core/outside-core.txt").exists()
        assert subprocess.run([str(exe), "--extract", str(target)], timeout=30).returncode != 0
        with zipfile.ZipFile(payload, "w") as archive:
            archive.writestr("../escape.txt", "must fail")
        data = payload.read_bytes()
        exe.write_bytes(stub.read_bytes() + data + struct.pack("<Q8s", len(data), b"DEVHUB01"))
        assert subprocess.run([str(exe), "--extract", str(root / "blocked")], timeout=30).returncode != 0
        assert not (root / "escape.txt").exists()
    print("Native extraction passed: spaces, Unicode, hidden files, identical copies, core extraction, overwrite refusal, traversal refusal", flush=True)


def installer(path: Path):
    with path.open("rb") as source:
        source.seek(-16, 2)
        length, magic = struct.unpack("<Q8s", source.read(16))
        assert magic == b"DEVHUB01"
        assert 0 < length < path.stat().st_size - 16
    expected = (path.parent / (path.name + ".sha256")).read_text().split()[0]
    with path.open("rb") as source:
        assert hashlib.file_digest(source, "sha256").hexdigest() == expected
    print("Installer trailer and SHA-256 passed", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runtime", action="store_true")
    parser.add_argument("--extraction", action="store_true")
    parser.add_argument("--installer", type=Path)
    args = parser.parse_args()
    if args.extraction: extraction()
    if args.runtime: runtime()
    if args.installer: installer(args.installer)
