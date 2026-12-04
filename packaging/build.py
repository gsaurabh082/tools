"""Build a private, self-contained Windows installer. Run with Python 3.12 x64.

All workspace files are archived, including hidden files and credentials. Only
this builder's generated build/ and dist/ directories are excluded (recursion).
The build fails on unreadable files rather than silently dropping them.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import time
import zipfile

ROOT = Path(__file__).resolve().parent.parent
HERE = ROOT / "packaging"
BUILD = HERE / "build"
DIST = HERE / "dist"
RUNTIME = BUILD / "runtime"


def run(args, **kwargs):
    print("Running:", " ".join(map(str, args)), flush=True)
    subprocess.run(list(map(str, args)), check=True, **kwargs)


def files(root: Path):
    mirrors = []
    def fail(error):
        # Windows can give a cache owner-only ACL. An explicitly authorized copy
        # in build/access-mirror preserves those files without changing its ACL.
        mirror = BUILD / "access-mirror" / Path(error.filename).relative_to(ROOT)
        if mirror.is_dir():
            mirrors.append(mirror)
            return
        raise error
    for folder, dirs, names in os.walk(root, onerror=fail, followlinks=True):
        base = Path(folder)
        # These are the only workspace exclusions. Never include our own output.
        dirs[:] = sorted(d for d in dirs if base / d not in (BUILD, DIST))
        for name in sorted(names):
            yield base / name
    for mirror in mirrors:
        yield from files(mirror)


def install_packages(key, requirements):
    target = RUNTIME / "packages" / key
    marker = target / ".devhub-dependencies.json"
    signature = hashlib.sha256("\n".join(requirements).encode()).hexdigest()
    if marker.exists() and json.loads(marker.read_text())["signature"] == signature:
        return
    if target.exists():
        raise RuntimeError(f"Incomplete/changed dependency build at {target}. Rename that folder and retry.")
    run([sys.executable, "-m", "pip", "install", "--disable-pip-version-check", "--no-warn-script-location", "--target", target, *requirements])
    marker.write_text(json.dumps({"signature": signature, "requirements": requirements}))


def prepare_runtime():
    if sys.platform != "win32" or sys.version_info[:2] != (3, 12):
        raise RuntimeError("Use Windows x64 Python 3.12 to build the native runtime.")
    python_root = Path(sys.base_prefix)
    dest = RUNTIME / "python"
    if not (dest / "python.exe").exists():
        dest.mkdir(parents=True, exist_ok=True)
        for source in python_root.iterdir():
            if source.is_file() and source.suffix.lower() in (".exe", ".dll", ".txt"):
                shutil.copy2(source, dest / source.name)
        # Ship a clean standard library; build-machine packages are installed below.
        shutil.copytree(python_root / "Lib", dest / "Lib", ignore=shutil.ignore_patterns("site-packages", "__pycache__"), dirs_exist_ok=True)
        for folder in ("DLLs", "tcl"):
            if (python_root / folder).exists():
                shutil.copytree(python_root / folder, dest / folder, dirs_exist_ok=True)
    hub_requirements = ["fastapi>=0.115,<1", "uvicorn[standard]>=0.30,<1", "psutil>=5.9"]
    install_packages("hub", hub_requirements)
    # Hub dependencies are always on Python's default search path.
    site = dest / "Lib" / "site-packages"
    site.mkdir(exist_ok=True)
    (site / "devhub.pth").write_text("../../../packages/hub\n", encoding="utf-8")
    projects = {
        "db": ["fastapi>=0.115,<1", "uvicorn>=0.30,<1", "pymysql", "httpx", "python-dotenv", "cryptography"],
        "dicom-send": ["fastapi>=0.115,<1", "uvicorn>=0.30,<1"],
        "dicomScan": ["fastapi>=0.115,<1", "uvicorn>=0.30,<1", "pydicom>=3,<4", "python-multipart"],
        "win-tool": ["fastapi>=0.115,<1", "uvicorn>=0.30,<1", "psutil"],
        "daily-activity-tracker": ["fastapi>=0.115,<1", "uvicorn>=0.30,<1"],
    }
    for project in ("Jira", "gitlab", "Jenkins", "DWInstaller", "DWTrace", "dicom-utility", "git-sync", "rdp", "kb/dosewatch-quickfind/backend"):
        requirement = ROOT / project / "requirements.txt"
        projects[project.removesuffix("/backend")] = ["-r", str(requirement)]
    for project, requirements in projects.items():
        install_packages(project.replace("/", "__"), requirements)
    node = Path(shutil.which("node.exe") or "")
    if not node.is_file():
        raise RuntimeError("Node.js must be installed on the build machine.")
    node_dest = RUNTIME / "node"
    if not (node_dest / "node.exe").exists():
        shutil.copytree(node.parent, node_dest, dirs_exist_ok=True)
    # Preserve every existing dependency. Verify the executable entry points exist;
    # installing new dependencies here would mutate the user's source tree.
    for project, entry in (
        ("BugDetection/sr-assistant/backend", "ts-node-dev/lib/bin.js"),
        ("BugDetection/sr-assistant/frontend", "vite/bin/vite.js"),
        ("kb/dosewatch-quickfind", "vinext/dist/cli.js"),
    ):
        if not (ROOT / project / "node_modules" / entry).is_file():
            raise RuntimeError(f"Missing Node dependencies in {project}; run npm ci there and retry.")
    # Native dependencies used by DICOM Send, EAR Viewer, patches and Git Sync.
    java_roots = sorted(Path("C:/Program Files/Amazon Corretto").glob("jdk*"))
    extras = [("git", Path("C:/Program Files/Git")),
              ("java", java_roots[-1] if java_roots else Path("__missing_java__")),
              ("dcm4che", ROOT.parent / "dcm4che-2.0.29-bin" / "dcm4che-2.0.29-bin" / "dcm4che-2.0.29")]
    for name, source in extras:
        target = RUNTIME / name
        if not source.is_dir():
            raise RuntimeError(f"Required native runtime not found: {source}")
        if not target.exists():
            print(f"Bundling native runtime: {name}", flush=True)
            shutil.copytree(source, target)
    wincolima = RUNTIME / "wincolima"
    if not (wincolima / "WinColima.exe").is_file():
        seven_zip = ROOT / "win-docker/apps/desktop/node_modules/7zip-bin/win/x64/7za.exe"
        setup = ROOT / "win-docker/apps/desktop/release/WinColima-0.1.7-setup.exe"
        run([seven_zip, "x", setup, "-o" + str(wincolima), "-y"])
    licenses = BUILD / "THIRD-PARTY-RUNTIMES.txt"
    licenses.write_text("Python runtime: https://docs.python.org/3/license.html\nNode.js runtime: https://github.com/nodejs/node/blob/main/LICENSE\nDependency licenses are included with their package directories.\n", encoding="utf-8")


def compile_exes():
    csc = Path(os.environ.get("WINDIR", "C:/Windows")) / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"
    if not csc.is_file():
        raise RuntimeError("Windows .NET Framework 4.x C# compiler is required.")
    common = [csc, "/nologo", "/target:winexe", "/platform:x64", "/optimize+", "/r:System.Windows.Forms.dll", "/r:System.Drawing.dll"]
    run([*common, f"/out:{BUILD / 'DevHub.exe'}", HERE / "Launcher.cs"])
    run([*common, "/r:System.IO.Compression.dll", "/r:System.IO.Compression.FileSystem.dll", "/r:System.Web.Extensions.dll", f"/out:{BUILD / 'Setup-stub.exe'}", HERE / "Setup.cs"])


def compact_payload(payload):
    """Store byte-identical files once; the installer restores every pathname."""
    output = BUILD / "compact-payload.zip"
    overrides = {f"packaging/{name}": (HERE / name).read_bytes()
                 for name in ("build.py", "Setup.cs", "verify.py", "README.md")}
    overrides["DevHub.exe"] = (BUILD / "DevHub.exe").read_bytes()
    aliases = {}
    canonical = {}
    with zipfile.ZipFile(payload) as source, zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED, compresslevel=1, allowZip64=True) as target:
        manifest = json.loads(source.read("devhub-install-manifest.json"))
        for index, record in enumerate(manifest["files"], 1):
            name = record["path"]
            data = overrides.get(name)
            if data is not None:
                record["sha256"] = hashlib.sha256(data).hexdigest()
                record["size"] = len(data)
            key = (record["sha256"], record["size"])
            if key in canonical:
                aliases[name] = canonical[key]
                continue
            canonical[key] = name
            with target.open(name, "w", force_zip64=True) as out:
                if data is not None:
                    out.write(data)
                else:
                    with source.open(name) as inp:
                        shutil.copyfileobj(inp, out, 1024 * 1024)
            if index % 10000 == 0:
                print(f"Compacted {index:,} logical files", flush=True)
        manifest["identical_file_copies"] = len(aliases)
        target.writestr("devhub-payload-aliases.json", json.dumps(aliases))
        target.writestr("devhub-install-manifest.json", json.dumps(manifest, indent=2))
    print(f"Compact payload: {output.stat().st_size / 1048576:.1f} MB; {len(aliases):,} identical copies retained", flush=True)
    if output.stat().st_size + (BUILD / "Setup-stub.exe").stat().st_size + 16 >= 2**32:
        raise RuntimeError("Payload exceeds the Windows executable limit; use stronger lossless compression.")
    return output, manifest, len(aliases)


def assemble(payload, manifest, alias_count):
    output = DIST / "DevHub-Setup.exe"
    with output.open("wb") as out:
        with (BUILD / "Setup-stub.exe").open("rb") as inp:
            shutil.copyfileobj(inp, out)
        with payload.open("rb") as inp:
            shutil.copyfileobj(inp, out)
        out.write(struct.pack("<Q8s", payload.stat().st_size, b"DEVHUB01"))
    with output.open("rb") as inp:
        digest = hashlib.file_digest(inp, "sha256").hexdigest()
    (DIST / "DevHub-Setup.exe.sha256").write_text(digest + "  DevHub-Setup.exe\n")
    (DIST / "build-report.json").write_text(json.dumps({"installer": str(output), "payload_zip": str(payload), "bytes": output.stat().st_size, "sha256": digest, "file_count": len(manifest["files"]), "identical_file_copies": alias_count, "workspace_exclusions": manifest["workspace_exclusions"]}, indent=2))
    print(f"Built {output} ({output.stat().st_size / 1048576:.1f} MB)", flush=True)


def build(resume=False):
    BUILD.mkdir(parents=True, exist_ok=True)
    DIST.mkdir(parents=True, exist_ok=True)
    prepare_runtime()
    compile_exes()
    payload = BUILD / "payload.zip"
    manifest = {"format": 1, "created": time.strftime("%Y-%m-%dT%H:%M:%S"), "files": [], "workspace_exclusions": ["packaging/build", "packaging/dist"], "private": True}
    print("Archiving complete workspace, including hidden files and local data…", flush=True)
    seen = set()
    with zipfile.ZipFile(payload, "a" if resume and payload.exists() else "w", zipfile.ZIP_DEFLATED, compresslevel=1, allowZip64=True) as archive:
        existing = set(archive.namelist())
        for base, prefix in ((ROOT, ""), (RUNTIME, "runtime/")):
            for source in files(base):
                mirror_root = BUILD / "access-mirror"
                relative = source.relative_to(mirror_root) if base == ROOT and source.is_relative_to(mirror_root) else source.relative_to(base)
                name = prefix + relative.as_posix()
                if name in seen:
                    raise RuntimeError(f"Duplicate payload path: {name}")
                seen.add(name)
                if name in existing:
                    # A previous failed build closes a valid ZIP. Keep its snapshot
                    # and recover its content hash without re-reading cloud files.
                    with archive.open(name) as inp:
                        digest = hashlib.file_digest(inp, "sha256").hexdigest()
                    manifest["files"].append({"path": name, "size": archive.getinfo(name).file_size, "sha256": digest})
                    continue
                before = source.stat()
                digest = hashlib.sha256()
                with source.open("rb") as inp, archive.open(name, "w", force_zip64=True) as out:
                    while block := inp.read(1024 * 1024):
                        out.write(block)
                        digest.update(block)
                if source.stat().st_mtime_ns != before.st_mtime_ns:
                    raise RuntimeError(f"File changed during packaging; stop the tool and retry: {source}")
                manifest["files"].append({"path": name, "size": before.st_size, "sha256": digest.hexdigest()})
                if len(seen) % 2000 == 0:
                    print(f"Archived {len(seen):,} files ({name})", flush=True)
        for name in ("DevHub.exe", "THIRD-PARTY-RUNTIMES.txt"):
            source = BUILD / name
            archive.write(source, name)
            manifest["files"].append({"path": name, "size": source.stat().st_size, "sha256": hashlib.sha256(source.read_bytes()).hexdigest()})
        archive.writestr("devhub-install-manifest.json", json.dumps(manifest, indent=2))
    print("Verifying compressed payload…", flush=True)
    with zipfile.ZipFile(payload) as archive:
        bad = archive.testzip()
        if bad:
            raise RuntimeError(f"Corrupt archived file: {bad}")
    payload, manifest, count = compact_payload(payload)
    assemble(payload, manifest, count)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--resume", action="store_true", help="Resume a failed build from its closed payload ZIP")
    parser.add_argument("--compact-existing", action="store_true", help="Compact an already completed full payload ZIP")
    args = parser.parse_args()
    if args.compact_existing:
        compile_exes()
        payload, manifest, count = compact_payload(BUILD / "payload.zip")
        assemble(payload, manifest, count)
    else:
        build(resume=args.resume)
