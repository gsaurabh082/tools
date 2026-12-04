"""Standalone DevHub-launched DoseWatch remote operations tool.

The UI binds to loopback through DevHub. Runtime credentials and license data
are passed to a local PowerShell process over stdin and are not added to job
logs. Optional defaults are read from defaults.json, which is plaintext by
request and excluded from Git.
"""
from __future__ import annotations

import base64
import hashlib
import json
import logging
import ntpath
import platform
import os
import re
import subprocess
import threading
import time
import uuid
import copy
import ipaddress
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from typing import Literal
from urllib.parse import unquote, urlsplit

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from pathlib import Path
from jenkins_releases import router as jenkins_router
from vm_history import VMHistory
import local_integrations
from credential_files import parse_export
import manual_workflows
import utility_packages
import job_controls
import upgrades
import operation_defaults
from component_jobs import router as components_router

ROOT = Path(__file__).resolve().parent
STATIC = ROOT / "static"
DEFAULTS_FILE = Path(os.environ.get('DW_DEFAULTS_FILE', str(ROOT / "defaults.json")))
DATA_DIR = Path(os.environ.get('DW_DATA_DIR', str(ROOT / 'data')))
PREVIEW_READ_ONLY = os.environ.get('DW_PREVIEW_READONLY') == '1'
vm_history = VMHistory(DATA_DIR / "history.sqlite3")
app = FastAPI(title="DoseWatch Remote Operations", docs_url=None, redoc_url=None)
app.include_router(jenkins_router)
app.include_router(components_router)
app.mount("/static", StaticFiles(directory=str(STATIC)), name="static")
log = logging.getLogger("dw-remote-operations")


@app.on_event("startup")
def recover_history() -> None:
    vm_history.interrupted()

_JOBS: dict[str, dict] = {}
_JOBS_LOCK = threading.Lock()
_BATCHES: dict[str, dict] = {}
_RUN_SLOTS = threading.BoundedSemaphore(4)
_RUN_PROCESSES: dict = {}
_RUN_PAYLOADS: dict = {}
_CANCEL_REQUESTS: set = set()
_REMOTE_STARTED: set = set()
# Only register manuals whose product version has been checked against the PDF.
MANUALS = {"3.4.3": {"document": "DOC2954578-8EN", "revision": "7"}}


def _version_metadata(version: str | None, source: str) -> dict:
    return {"version": version, "source": source, "manual": copy.deepcopy(MANUALS.get(version))}


def _package_metadata(url: str) -> dict:
    # Inspect the filename only, never guess a version from a build/job directory.
    try:
        path = urlsplit(url).path
    except ValueError:
        return _version_metadata(None, "undetected")
    for _ in range(3):
        path = unquote(path)
    filename = path.rsplit("/", 1)[-1]
    match = re.fullmatch(
        r"(?:dwinstaller|dosewatch|dw)(?:[_-]windows[_-]x64)?[_-]v?"
        r"(\d+(?:[._]\d+){2,3}(?:[-+][A-Za-z0-9][A-Za-z0-9._-]*)?)\.(?:zip|exe)",
        filename, re.IGNORECASE,
    )
    version = match.group(1).replace("_", ".") if match else None
    return _version_metadata(version, "package filename" if version else "undetected")
JOB_LOG_LINES = 3000  # a console-mode install prints thousands of lines; keep enough to diagnose it

STEPS = {
    "dictionary": [("connect","Connect to master core VM"),("download","Download dictionary package"),
                   ("extract","Verify MD5 and extract package"),("vendor","Complete dictionary wizard in RDP"),
                   ("report","Report dictionary update result")],
    "tools": [("connect", "Connect through WinRM"), ("prepare", "Check WinGet"),
              ("chrome", "Process Chrome selection"), ("heidisql", "Process HeidiSQL selection"),
              ("notepadpp", "Process Notepad++ selection"), ("winrar", "Process WinRAR selection"), ("report", "Report tool installation results")],
    "command": [("connect", "Connect through WinRM"), ("prepare", "Prepare command session"),
                ("execute", "Run command with timeout"), ("report", "Report output and exit code")],
    "check": [("connect", "Connect through WinRM"), ("verify", "Verify remote session")],
    "verify": [("connect", "Connect through WinRM"), ("inspect", "Inspect folders, services and settings"),
               ("report", "Summarise results")],
    "install": [("connect", "Connect through WinRM"), ("tools", "Prepare VM and optional tools"),
                ("download", "Download package"), ("extract", "Extract installer"),
                ("configure", "Configure response file"), ("vendor", "Complete prompts in RDP"),
                ("database", "Configure database (if selected)"), ("secrets", "Load password details (when supported)"),
                ("cleanup", "Finish and clean up (if selected)")],
    "uninstall": [("connect", "Connect through WinRM"), ("locate", "Read installed configuration"),
                  ("stop", "Stop DoseWatch services"), ("preserve", "Prepare data retention"),
                  ("vendor", "Run vendor uninstall with OpenBao fix"),
                  ("components", "Clean selected components and services"),
                  ("environment", "Process selected environment cleanup"),
                  ("restore", "Remove app and restore retained data"), ("cleanup", "Finish cleanup")],
}
STEPS.update(manual_workflows.STEPS)
STEPS['packagecheck']=[('connect','Connect to VM'),('inspect','Find complete cached packages'),('report','Report available packages')]


@app.exception_handler(RequestValidationError)
async def validation_error_handler(_request: Request, _exc: RequestValidationError) -> JSONResponse:
    # Default validation details can echo input values, including secrets.
    return JSONResponse(status_code=422, content={"detail": "One or more inputs are invalid or too long."})


operation_defaults.reader = lambda: _read_defaults()


class TargetIn(operation_defaults.SavedDefaults):
    host: str = Field(min_length=1, max_length=253)
    username: str = Field(default="", max_length=255)
    password: str = Field(default="", max_length=512)


class DatabaseAccessIn(operation_defaults.SavedDefaults):
    defaults_section = 'database'
    host: str = Field(min_length=1,max_length=253)
    port: int = Field(default=3306,ge=1,le=65535)
    user: str = Field(default='root',min_length=1,max_length=100)
    password: str = Field(default='',max_length=512)
    database: str = Field(default='',max_length=128)
    use_default_password: bool = True


class DictionaryIn(TargetIn):
    zip_url: str = Field(min_length=1,max_length=2048)
    package_md5: str = Field(min_length=32,max_length=32)
    staging_dir: str = Field(default=r'C:\DWInstall',max_length=260)
    target_role: Literal['single','core-master'] = 'single'


@app.post('/api/components/dictionary/install')
def install_dictionary(request:DictionaryIn) -> dict:
    _validate_common(request)
    _validate_windows_folder(request.staging_dir,'Dictionary staging folder')
    if not re.fullmatch(r'https?://\S+',request.zip_url,re.IGNORECASE) or not re.fullmatch(r'[a-fA-F0-9]{32}',request.package_md5):
        raise HTTPException(422,'Supply an HTTP(S) dictionary ZIP URL and its expected MD5.')
    payload=_payload(request);payload['role']=request.target_role
    return _create_jobs('dictionary',[payload])


@app.post('/api/integrations/rdp')
def integrated_rdp(request: TargetIn) -> dict:
    _validate_common(request)
    if request.username or request.password:
        return {**connect_rdp(request),'source':'Windows RDP'}
    try:
        result=local_integrations.saved_rdp(request.host)
        if result.get('found'):return {**result,'source':'local-setup RDP Host Manager'}
    except HTTPException:
        # Keep existing direct RDP available when DevHub is not running.
        pass
    return {**connect_rdp(request),'source':'Windows RDP with local defaults'}


@app.post('/api/integrations/database')
def integrated_database(request: DatabaseAccessIn) -> dict:
    _validate_common(TargetIn(host=request.host))
    if any(any(ord(char)<32 or char in '<>\"\'&' for char in value) for value in (request.user,request.database)):
        raise HTTPException(422,'Database username/name contains unsupported characters.')
    password=operation_defaults.database_password(request.user,request.password,request.use_default_password)
    return local_integrations.database(request.host,request.port,request.user,password,request.database)


class InstallerMetadataIn(operation_defaults.SavedDefaults):
    defaults_section = 'install'
    zip_url: str = Field(default="", max_length=2048)


@app.post("/api/installer-metadata")
def installer_metadata(request: InstallerMetadataIn) -> dict:
    url = request.zip_url.strip() or str(_read_defaults().get("zip_url", ""))
    try:
        return _package_metadata(url)
    except ValueError:
        return _version_metadata(None, "undetected")


class InstallIn(TargetIn):
    defaults_section = 'install'
    installation_mode: Literal['install','upgrade'] = 'install'
    upgrade_target_version: str = Field(default='', max_length=40)
    upgrade_from_version: str = Field(default='', max_length=40)
    upgrade_backup_reference: str = Field(default='', max_length=500)
    resume_from: Literal['prepare','connect','tools','download','extract','configure','vendor','database','secrets','cleanup'] = 'prepare'
    replace_drives: bool = True
    unattended: bool = True
    map_package_drives_to_c: bool = True
    preserve_generated_secrets: bool = True
    zip_url: str = Field(default="", max_length=2048)
    staging_dir: str = Field(default=r"C:\DWInstall", min_length=3, max_length=260)
    install_root: str = Field(default=r"C:\SerphyDose", min_length=3, max_length=260)
    system_id: str = Field(default="", max_length=128)
    serial_number: str = Field(default="", max_length=128)
    varfile_overrides: str = Field(default="", max_length=12000)
    license_key: str = Field(default="", max_length=512)
    secrets_path: str = Field(default="", max_length=260)
    serphy_password: str = Field(default="", max_length=512)
    admin_password: str = Field(default="", max_length=512)
    apply_root_grant: bool = True
    mysql_path: str = Field(default="", max_length=260)
    mysql_host: str = Field(default="127.0.0.1", max_length=253)
    mysql_port: int = Field(default=3306, ge=1, le=65535)
    current_root_password: str = Field(default="", max_length=512)
    new_root_password: str = Field(default="", max_length=512)
    current_root_has_no_password: bool = False
    cleanup_staging: bool = False
    install_chrome: bool = False
    install_heidisql: bool = False
    install_notepadpp: bool = False
    package_md5: str = Field(default="", max_length=32)
    allow_untrusted_cert: bool = False
    force_download: bool = False
    data_dir: str = Field(default="C:/DoseWatch_Database", max_length=260)
    jms_dir: str = Field(default="C:/jmsLocalRepository", max_length=260)
    esb_dir: str = Field(default="C:/esbJmsLocalRepository", max_length=260)


class UninstallIn(TargetIn):
    defaults_section = 'uninstall'
    install_root: str = Field(default=r"C:\SerphyDose", min_length=3, max_length=260)
    uninstaller_path: str = Field(default="", max_length=260)
    data_disposition: Literal["Preserve", "Delete"] = "Preserve"
    data_paths: list[str] = Field(default_factory=lambda: [
        r"C:\SerphyDose\data", r"C:\SerphyDose\secrets.json"
    ])
    confirmation: str = ""
    remove_database_components: bool = False
    remove_legacy_components: bool = False
    remove_environment_variables: bool = False
    external_data_paths: list[str] = Field(default_factory=list, max_length=20)


class VerifyIn(TargetIn):
    """Read-only check of what is (or is no longer) present on a VM."""
    defaults_section = 'verify'
    install_root: str = Field(default=r"C:\SerphyDose", min_length=3, max_length=260)
    expect: Literal["removed", "installed"] = "removed"
    dw_port: int = Field(default=8080, ge=1, le=65535)
    dl_port: int = Field(default=9080, ge=1, le=65535)
    db_port: int = Field(default=3306, ge=1, le=65535)
    https: bool = False
    check_paths: list[str] = Field(default_factory=lambda: [
        r"C:\DoseWatch_Database", r"C:\GE_Data", r"C:\GE_Install"
    ])


class ToolsIn(operation_defaults.SavedDefaults):
    defaults_section = 'tools'
    packages: list[Literal["chrome", "heidisql", "notepadpp", "winrar"]] = Field(min_length=1, max_length=4)
    timeout_seconds: int = Field(default=1800, ge=30, le=7200)


class CommandIn(operation_defaults.SavedDefaults):
    defaults_section = 'command'
    command: str = Field(min_length=1, max_length=16000)
    shell: Literal["powershell", "cmd"] = "powershell"
    working_directory: str = Field(default="C:\\", max_length=260)
    timeout_seconds: int = Field(default=300, ge=5, le=7200)
    redact_values: list[str] = Field(default_factory=list, max_length=20)


class BatchTarget(TargetIn):
    role: Literal["single", "database", "core-master", "core-slave", "link-master", "link-slave"] = "single"
    system_id: str = Field(default="", max_length=128)
    varfile_overrides: str = Field(default="", max_length=12000)


class BatchIn(BaseModel):
    topology: Literal["independent", "distributed"] = "independent"
    operation: Literal["check", "verify", "install", "uninstall", "tools", "command"]
    targets: list[BatchTarget] = Field(min_length=1, max_length=30)
    parallelism: int = Field(default=1, ge=1, le=4)
    install: InstallIn | None = None
    uninstall: UninstallIn | None = None
    verify: VerifyIn | None = None
    tools: ToolsIn | None = None
    command: CommandIn | None = None


def _validate_common(data: TargetIn) -> None:
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9.-]*", data.host):
        raise HTTPException(422, "VM address must be a hostname or IP address without a port.")
    if "\r" in data.username or "\n" in data.username:
        raise HTTPException(422, "Username contains an invalid line break.")
    if any(ch in data.password for ch in ("\r", "\n", "\x00")):
        raise HTTPException(422, "Password contains an unsupported control character.")


def _validate_windows_folder(path: str, label: str) -> None:
    normalized = ntpath.normpath(path.strip().replace("/", "\\"))
    if not re.fullmatch(r'[A-Za-z]:\\[^<>:"|?*\r\n]+', normalized):
        raise HTTPException(422, f"{label} must be an absolute folder path such as C:\\SerphyDose.")
    drive, tail = ntpath.splitdrive(normalized)
    if not drive or not tail.startswith("\\") or tail == "\\":
        raise HTTPException(422, f"{label} cannot be a drive root.")


def _powershell_path() -> str:
    return "powershell.exe" if platform.system() == "Windows" else "pwsh"


def _powershell_env() -> dict:
    env = dict(os.environ)
    if platform.system() == 'Windows':
        # A Python server launched from PowerShell 7 can inherit incompatible Core
        # modules. This runner uses Windows PowerShell and only its built-in modules.
        native = ntpath.join(env.get('SystemRoot',r'C:\Windows'),r'System32\WindowsPowerShell\v1.0\Modules')
        shared = ntpath.join(env.get('ProgramFiles',r'C:\Program Files'),r'WindowsPowerShell\Modules')
        env['PSModulePath'] = os.pathsep.join((native, shared))
    return env


def _redact(line: str, payload: dict) -> str:
    # Some bundled Windows tools interleave NUL bytes in their log output.
    line = line.replace('\x00', '')
    marker = re.match(r'^\[DWSTEP:([a-z]+)\]', line)
    prefix = marker.group(0) if marker and any(marker.group(1) == key for steps in STEPS.values() for key, _ in steps) else ''
    if prefix:
        line = line[len(prefix):]
    for value in payload.get("redact_values", []):
        if value:
            line = line.replace(value, "[redacted]")
    if payload.get("command"):
        line = line.replace(payload["command"], "[command text]")
    # Overrides may contain db.password or other confidential site values.
    for entry in str(payload.get("varfile_overrides", "")).splitlines():
        if "=" in entry and not entry.lstrip().startswith("#"):
            value = entry.split("=", 1)[1].strip()
            if value:
                line = line.replace(value, "[redacted]")
    for key in ("password", "db_password", "license_key", "serphy_password", "admin_password", "current_root_password", "new_root_password", "zip_url"):
        value = payload.get(key)
        if value:
            line = line.replace(value, "[redacted]")
    encoded = base64.b64encode(json.dumps(payload, ensure_ascii=False).encode("utf-8")).decode("ascii")
    if encoded:
        line = line.replace(encoded, "[redacted payload]")
    line = manual_workflows.scrub(line)
    # Vendor messages also use prose such as "PASSWORD from old to new".
    # Generated values are unknown to the submitted payload, so redact the tail.
    return prefix + re.sub(r'(?im)((?:password|passwd|secret|token|license|authorization|GE_BAO_STATIC_KEY|GE_BAO_RECOVERY_KEY_\d+))[^\r\n]*', r'\1 [redacted]', line)


def _stdin_script(script: str) -> str:
    """Prepare a script for `powershell -Command -`.

    PowerShell reads stdin like an interactive console: when the script ends inside/after a multi-line
    block with no trailing blank line, it silently runs nothing and exits 0. Always end with a blank line.
    """
    # A top-level stdin error otherwise aborts only that console statement and the
    # following statements continue. Keep credential setup and execution in one guard.
    return "& {\n$ErrorActionPreference = 'Stop'\ntry {\n" + script.rstrip() + "\n} catch {\nWrite-Output ('Runner failed: ' + $_.Exception.Message)\nexit 1\n}\n}\n\n"


def _remote_script(payload: dict, operation: str) -> str:
    if operation == 'reboot':
        return manual_workflows.reboot_script(payload)
    encoded = base64.b64encode(json.dumps(payload, ensure_ascii=False).encode("utf-8")).decode("ascii")
    template = r'''$ErrorActionPreference = 'Stop'
$payloadJson = [Text.Encoding]::UTF8.GetString([Convert]::FromBase64String('__PAYLOAD__'))
$cfg = $payloadJson | ConvertFrom-Json
$sec = ConvertTo-SecureString $cfg.password -AsPlainText -Force
$credentialUser = $cfg.username
if ($credentialUser.StartsWith('.\')) { $credentialUser = $cfg.host + '\' + $credentialUser.Substring(2) }
$credential = [System.Management.Automation.PSCredential]::new($credentialUser, $sec)
$operation = '__OPERATION__'
$operationTimeout = if ($operation -eq 'check') { 20000 } elseif ($operation -eq 'verify') { 120000 } else { 14400000 }
$sessionOptions = New-PSSessionOption -OpenTimeout 15000 -OperationTimeout $operationTimeout

$remoteBlock = {
    param($c, $op)
    $ErrorActionPreference = 'Stop'
    # Every operation must run elevated on the VM; stop early with a clear message otherwise.
    $dwIdentity = [Security.Principal.WindowsIdentity]::GetCurrent()
    if (-not ([Security.Principal.WindowsPrincipal]::new($dwIdentity)).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
        throw "The remote session for $($dwIdentity.Name) is not running as an elevated administrator. Nothing was changed."
    }
    Write-Output "Running as administrator: $($dwIdentity.Name) (elevated)."
    function Save-DwDiagnostics([bool]$EmitReport = $false) {
        try {
            $snapshot = [ScriptBlock]::Create([Text.Encoding]::UTF8.GetString([Convert]::FromBase64String('__DIAGNOSTICS_SCRIPT__')))
            & $snapshot $c $EmitReport
        } catch { Write-Output '[WARN] Diagnostic collection could not finish. Inspect the VM logs.' }
    }
    # Leftover installers from earlier runs (for example when the tool restarted mid-run) keep running on the VM and
    # collide with a new run. Stop only tasks named DWInstall-* and processes that live in the staging folder.
    # A short fingerprint of the package source, stored beside each downloaded package so it can be recognised and reused.
    function Get-UrlHash([string]$text) {
        $sha = [Security.Cryptography.SHA256]::Create()
        try { return ([BitConverter]::ToString($sha.ComputeHash([Text.Encoding]::UTF8.GetBytes($text))) -replace '-', '').Substring(0, 16) } finally { $sha.Dispose() }
    }
    function Stop-StaleInstallers {
        $stageRoot = if ($c.staging_dir) { [IO.Path]::GetFullPath([string]$c.staging_dir).TrimEnd('\') } else { 'C:\DWInstall' }
        $found = 0
        foreach ($t in @(Get-ScheduledTask -ErrorAction SilentlyContinue | Where-Object { $_.TaskName -like 'DWInstall-*' })) {
            Stop-ScheduledTask -TaskName $t.TaskName -ErrorAction SilentlyContinue
            Unregister-ScheduledTask -TaskName $t.TaskName -Confirm:$false -ErrorAction SilentlyContinue
            Write-Output "Removed leftover installer task $($t.TaskName)."
            $found++
        }
        $prefix = $stageRoot + '\'
        $stale = @(Get-CimInstance Win32_Process -ErrorAction SilentlyContinue | Where-Object {
            $_.ProcessId -ne $PID -and (($_.ExecutablePath -and $_.ExecutablePath.StartsWith($prefix, [StringComparison]::OrdinalIgnoreCase)) -or
                ($_.CommandLine -and $_.CommandLine.IndexOf($prefix, [StringComparison]::OrdinalIgnoreCase) -ge 0))
        })
        foreach ($p in $stale) {
            Write-Output "Ending leftover installer process $($p.Name) (PID $($p.ProcessId))."
            Stop-Process -Id $p.ProcessId -Force -ErrorAction SilentlyContinue
            $found++
        }
        # Old package folders from earlier runs hold a 5 GB zip plus an extracted copy each. Only folders created by this
        # tool (DoseWatch-<32 hex>) directly under the staging folder are removed; junctions are never followed.
        # Keep the newest complete package that matches this install's source so a retry does not download it again.
        $keepDir = $null
        if (-not $c.force_download -and $c.zip_url -and (Test-Path -LiteralPath $stageRoot)) {
            $wantHash = Get-UrlHash ([string]$c.zip_url)
            foreach ($cand in @(Get-ChildItem -LiteralPath $stageRoot -Directory -Force -ErrorAction SilentlyContinue | Where-Object { $_.Name -match '^DoseWatch-[0-9a-f]{32}$' } | Sort-Object LastWriteTime -Descending)) {
                if ($cand.Attributes -band [IO.FileAttributes]::ReparsePoint) { continue }
                $markerFile = Join-Path $cand.FullName 'package-info.json'
                if (-not (Test-Path -LiteralPath $markerFile)) { continue }
                try { $markerInfo = Get-Content -LiteralPath $markerFile -Raw | ConvertFrom-Json } catch { continue }
                if ($markerInfo.url_hash -eq $wantHash -and $markerInfo.complete) { $keepDir = $cand.FullName; break }
            }
        }
        # Keep all installer folders and generated secrets for checkpoint resume.
        if ($keepDir) { Write-Output "Keeping the package already on the VM for reuse: $keepDir" }
        if (-not $found) { Write-Output 'No leftover installer sessions from earlier runs.' }
    }
    if ($op -eq 'uninstall' -or ($op -eq 'install' -and $c.resume_from -in @('prepare',$null,''))) { Stop-StaleInstallers }
    function Quote-PS([string]$v) { "'" + $v.Replace("'", "''") + "'" }
    function Set-VarValue([string]$content, [string]$key, [string]$value) {
        $pattern = '(?m)^\s*' + [Regex]::Escape($key) + '\s*=.*$'
        $newLine = "$key=$value"
        if ([Regex]::IsMatch($content, $pattern)) {
            return [Regex]::Replace($content, $pattern, [System.Text.RegularExpressions.MatchEvaluator]{ param($m) $newLine })
        }
        return $content.TrimEnd() + "`r`n$newLine`r`n"
    }
    function Find-UserEntry($node, [string]$wanted, [System.Collections.Generic.List[object]]$found) {
        if ($null -eq $node) { return }
        if ($node -is [Array]) { foreach ($item in $node) { Find-UserEntry $item $wanted $found }; return }
        if ($node -is [PSCustomObject]) {
            $props = $node.PSObject.Properties
            if ($props['user'] -and [string]$props['user'].Value -ieq $wanted -and $props['password']) { $found.Add($node) }
            foreach ($prop in $props) { Find-UserEntry $prop.Value $wanted $found }
        }
    }
    function Set-DwSecret([string]$path, [string]$user, [string]$value) {
        $doc = Get-Content -LiteralPath $path -Raw | ConvertFrom-Json
        $found = [System.Collections.Generic.List[object]]::new()
        Find-UserEntry $doc $user $found
        $entry = $found | Select-Object -First 1
        if (-not $entry) {
            $label = switch ($user) { 'serphy' { 'DoseWatch serphy password' } 'admin' { 'DoseWatch admin password' } 'root' { 'DoseWatch database root password' } default { $user } }
            $entry = [pscustomobject]@{ user = $user; label = $label; password = $value }
            if ($doc -is [Array]) {
                $container = $doc | Where-Object { $_.name -ieq 'DoseWatch' } | Select-Object -First 1
                if (-not $container) {
                    $container = [pscustomobject]@{ name = 'DoseWatch'; version = $c.detected_version; secrets = @() }
                    $doc = @($doc) + $container
                }
                $container.secrets = @($container.secrets) + $entry
            } elseif ($doc.PSObject.Properties['secrets']) { $doc.secrets = @($doc.secrets) + $entry }
            else { $doc | Add-Member -NotePropertyName secrets -NotePropertyValue @($entry) }
        }
        Copy-Item -LiteralPath $path -Destination ($path + '.bak-' + [guid]::NewGuid().ToString('N'))
        $entry.password = $value
        ConvertTo-Json -InputObject $doc -Depth 100 | Set-Content -LiteralPath $path -Encoding UTF8
    }
    function Invoke-InteractiveTask([string]$name, [string]$runner, [string]$marker, [string]$runAs, [string]$workingDirectory, [string]$ownedExecutable) {
        $psExe = Join-Path $env:SystemRoot 'System32\WindowsPowerShell\v1.0\powershell.exe'
        # The wizard is a scheduled task with an interactive logon: it appears only in that account's ACTIVE session.
        $accountName = $runAs.Split('\')[-1]
        $sessionLines = @(& "$env:SystemRoot\System32\quser.exe" 2>$null | Where-Object { $_ -match '\S' })
        $mine = @($sessionLines | Where-Object { $_ -match ('(?i)(^|\s|>)' + [Regex]::Escape($accountName) + '\s') })
        if ($sessionLines.Count -gt 1) {
            Write-Output ("Sessions for ${accountName}: " + $(if ($mine.Count) { (($mine | ForEach-Object { ($_ -replace '\s{2,}', ' | ').Trim() }) -join ' ; ') } else { 'none' }))
            if (-not ($mine | Where-Object { $_ -match '(?i)\bActive\b' })) {
                throw "No active session for $runAs. Open an RDP connection as $runAs and keep it connected (not disconnected or minimized to a lock screen), then retry."
            }
        } else { Write-Output 'Could not list sessions (quser returned nothing); launching the task anyway.' }
        $arguments = '-NoProfile -ExecutionPolicy Bypass -File "' + $runner + '"'
        $action = New-ScheduledTaskAction -Execute $psExe -Argument $arguments -WorkingDirectory $workingDirectory
        $principal = New-ScheduledTaskPrincipal -UserId $runAs -LogonType Interactive -RunLevel Highest
        if ($c.control_id) {
            $taskOwner=Join-Path $env:ProgramData ('DoseWatchVmTools\Operations\'+$c.control_id+'\task.json')
            @{name=$name;runner=$runner;executable=$ownedExecutable;started=[datetime]::UtcNow.ToString('o')} | ConvertTo-Json -Compress | Set-Content -LiteralPath $taskOwner -Encoding UTF8
        }
        Register-ScheduledTask -TaskName $name -Action $action -Principal $principal -Force | Out-Null
        Start-ScheduledTask -TaskName $name
        Write-Output 'Interactive installer task started. Complete its visible prompts in the RDP window.'
        $limit = if ($op -eq 'checksengine') { (Get-Date).AddMinutes(26) } else { (Get-Date).AddHours(4) }
        $lastEstimate = [DateTime]::UtcNow.AddSeconds(-30)
        $lastSnapshot = [DateTime]::UtcNow.AddSeconds(-60)
        while ((Get-Date) -lt $limit) {
            Start-Sleep -Seconds 3
            if ($op -eq 'install' -and ([DateTime]::UtcNow - $lastSnapshot).TotalSeconds -ge 15) {
                Save-DwDiagnostics
                $lastSnapshot = [DateTime]::UtcNow
            }
            # Estimate only: the vendor wizard reports no progress, so compare files landed in the install root with the extracted package size.
            if ($dwExpectedBytes -gt 0 -and ([DateTime]::UtcNow - $lastEstimate).TotalSeconds -ge 15) {
                $lastEstimate = [DateTime]::UtcNow
                if (Test-Path -LiteralPath $c.install_root) {
                    $landed = [int64](Get-ChildItem -LiteralPath $c.install_root -Recurse -File -Force -ErrorAction SilentlyContinue | Measure-Object Length -Sum).Sum
                    $estimate = [math]::Min(99, [int][math]::Floor($landed * 100 / $dwExpectedBytes))
                    Write-Output ('[DWPROGRESS:install:{0}:{1} GB written (estimate)]' -f $estimate, [math]::Round($landed / 1GB, 2))
                }
            }
            if (Test-Path -LiteralPath $marker) { break }
            $task = Get-ScheduledTask -TaskName $name -ErrorAction SilentlyContinue
            if ($task -and $task.State -ne 'Running' -and (Get-Date) -gt $started.AddSeconds(20)) {
                throw "Interactive task ended before its status marker appeared (state $($task.State)). Check that the VM has an active RDP login for $runAs."
            }
        }
        if ($op -eq 'install') { Save-DwDiagnostics $true }
        if (-not (Test-Path -LiteralPath $marker)) { throw 'Interactive install/uninstall did not finish within four hours.' }
        $exitCode = [int](Get-Content -LiteralPath $marker -Raw)
        Unregister-ScheduledTask -TaskName $name -Confirm:$false -ErrorAction SilentlyContinue
        if ($exitCode -ne 0) { throw "Vendor process exited with code $exitCode." }
    }

    if ($op -eq 'packagecheck') {
        Write-Output '[DWSTEP:inspect] Checking cached installation packages'
        $probe=[ScriptBlock]::Create([Text.Encoding]::UTF8.GetString([Convert]::FromBase64String('__PACKAGE_PROBE__')))
        & $probe | ForEach-Object { Write-Output ('[output] '+$_) }
        Write-Output '[DWSTEP:report] Package inspection finished'
        return
    }
    if ($op -in @('readiness','checksengine','diagnostics','audit','manualentry','dbconfig')) {
        $manual = [ScriptBlock]::Create([Text.Encoding]::UTF8.GetString([Convert]::FromBase64String('__MANUAL_SCRIPT__')))
        & $manual $c $op
        return
    }
    # This installer expects MariaDB's MSI to run before its own actions; neither -q nor -c runs that step, so do it here
    # from the package's own MSI with values from the edited response file. The password is never printed.
    function Install-MariaDbFromPackage([string]$packageDir, [string]$varfilePath) {
        $mysqld = 'C:\Program Files\MariaDB 10.11\bin\mysqld.exe'
        if (Test-Path -LiteralPath $mysqld) { Write-Output 'MariaDB server is already installed; skipping the MariaDB step.'; return }
        $settings = @{}
        foreach ($line in (Get-Content -LiteralPath $varfilePath)) {
            if ($line -match '^\s*([^#!][^=]*?)\s*=\s*(.*)$') { $settings[$Matches[1].Trim()] = $Matches[2].Trim().Replace('\\', '\').Replace('\:', ':') }
        }
        if ($settings['DB.install'] -ne 'true') { Write-Output 'The response file does not install a local database; skipping the MariaDB step.'; return }
        $msi = Get-ChildItem -LiteralPath $packageDir -Recurse -Filter 'mariadb-*-winx64.msi' -File | Select-Object -First 1
        if (-not $msi) { throw 'The package has no MariaDB MSI, but the response file asks for a local database.' }
        $dataDir = ([string]$settings['DB.dataDirLocation']).Replace('/', '\').TrimEnd('\')
        $port = if ($settings['db.serverPort']) { [string]$settings['db.serverPort'] } else { '3306' }
        if (-not $dataDir -or -not $settings['db.password']) { throw 'The response file is missing DB.dataDirLocation or db.password.' }
        $installDir = 'C:\Program Files\MariaDB 10.11'
        if ((Test-Path -LiteralPath $installDir) -and -not (Test-Path -LiteralPath $mysqld)) {
            # The MSI refuses a non-empty install folder; an earlier incomplete run leaves a lone my.ini there.
            Write-Output "Removing the leftover MariaDB folder from an earlier incomplete install: $installDir"
            Remove-Item -LiteralPath $installDir -Recurse -Force -ErrorAction Stop
        }
        $msiLog = Join-Path (Split-Path -Parent $packageDir) 'mariadb-msi.log'
        Write-Output "Installing MariaDB from the package MSI ($($msi.Name)); service 'GE Dose DB', data folder $dataDir, port $port."
        $msiArgs = @('/i', ('"' + $msi.FullName + '"'), '/qn', '/norestart', 'SERVICENAME="GE Dose DB"', ('PASSWORD="' + $settings['db.password'] + '"'),
            ('PORT=' + $port), ('DATADIR="' + $dataDir + '"'), 'UTF8=1', 'ALLOWREMOTEROOTACCESS=true', ('/L*v "' + $msiLog + '"'))
        $p = Start-Process -FilePath 'msiexec.exe' -ArgumentList ($msiArgs -join ' ') -Wait -PassThru -WindowStyle Hidden
        $code = $p.ExitCode
        if ($code -notin @(0, 3010)) {
            Write-Output "MariaDB MSI failed with exit code $code. Error lines from its log (secrets masked):"
            if (Test-Path -LiteralPath $msiLog) {
                Select-String -LiteralPath $msiLog -Pattern 'Return value 3|Error \d{4}|exists and is not empty|Installation failed|Rollback' | Select-Object -First 8 |
                    ForEach-Object { Write-Output ('MSI log> ' + ($_.Line.Trim() -replace '(?i)(password|pwd)\s*[=:]\s*\S+', '$1=****')) }
            }
            Remove-Item -LiteralPath $msiLog -Force -ErrorAction SilentlyContinue
            throw "MariaDB MSI failed with exit code $code."
        }
        Remove-Item -LiteralPath $msiLog -Force -ErrorAction SilentlyContinue
        $svc = Get-Service -Name 'GE Dose DB' -ErrorAction SilentlyContinue
        Write-Output ("MariaDB installed. Service 'GE Dose DB': " + $(if ($svc) { $svc.Status } else { 'not found' }) + '; mysqld.exe present: ' + (Test-Path -LiteralPath $mysqld))
    }

    # Use install4j unattended mode; console mode (-c) can wait forever for an answer.
    # MariaDB is provisioned separately before invoking this runner.
    function Invoke-ConsoleInstall([string]$exe, [string]$varfilePath, [string]$installRootPath, [int]$TimeoutSeconds = 14400) {
        $si = New-Object System.Diagnostics.ProcessStartInfo
        $si.FileName = $exe
        $si.Arguments = '-q -console -overwrite -varfile "' + $varfilePath + '"'
        $si.WorkingDirectory = Split-Path -Parent $exe
        $si.UseShellExecute = $false
        $si.RedirectStandardInput = $true
        $si.RedirectStandardOutput = $true
        $si.RedirectStandardError = $true
        $si.CreateNoWindow = $true
        $proc = New-Object System.Diagnostics.Process
        $proc.StartInfo = $si
        [void]$proc.Start()
        $errTask = $proc.StandardError.ReadToEndAsync()
        $proc.StandardInput.Close()
        $lastEstimate = [DateTime]::UtcNow.AddSeconds(-30)
        $lastServiceCheck = [DateTime]::UtcNow
        $serviceStopState = @{}
        $watchdog = [ScriptBlock]::Create([Text.Encoding]::UTF8.GetString([Convert]::FromBase64String('__SERVICE_WATCHDOG__')))
        $limit = [DateTime]::UtcNow.AddSeconds($TimeoutSeconds)
        try {
            $read = $proc.StandardOutput.ReadLineAsync()
            while ($true) {
                if ($null -ne $read -and $read.Wait(1000)) {
                    $line = $read.GetAwaiter().GetResult()
                    if ($null -eq $line) { $read = $null }
                    else {
                        $clean = ($line -replace '(?i)((password|passwd|pwd|secret|token|license\w*|key)\s*[:=]\s*)\S+', '$1****').TrimEnd()
                        if ($clean.Trim()) { Write-Output $clean }
                        $read = $proc.StandardOutput.ReadLineAsync()
                    }
                }
                if ($null -eq $read -and $proc.WaitForExit(1000)) { break }
                if (([DateTime]::UtcNow - $lastServiceCheck).TotalSeconds -ge 5) {
                    $lastServiceCheck = [DateTime]::UtcNow
                    & $watchdog $serviceStopState $installRootPath
                }
                if ($dwExpectedBytes -gt 0 -and ([DateTime]::UtcNow - $lastEstimate).TotalSeconds -ge 15 -and (Test-Path -LiteralPath $installRootPath)) {
                    $lastEstimate = [DateTime]::UtcNow
                    $landed = [int64](Get-ChildItem -LiteralPath $installRootPath -Recurse -File -Force -ErrorAction SilentlyContinue | Measure-Object Length -Sum).Sum
                    Write-Output ('[DWPROGRESS:install:{0}:{1} GB written (estimate)]' -f [math]::Min(99, [int][math]::Floor($landed * 100 / $dwExpectedBytes)), [math]::Round($landed / 1GB, 2))
                }
                if ([DateTime]::UtcNow -gt $limit) { throw "The installer did not finish within $TimeoutSeconds seconds." }
            }
            $proc.WaitForExit()
        } finally {
            if (-not $proc.HasExited) {
                try { & taskkill.exe /PID $proc.Id /T /F 2>&1 | Out-Null } catch {}
                if (-not $proc.HasExited) { $proc.Kill() }
            }
        }
        $errText = $errTask.GetAwaiter().GetResult()
        foreach ($errLine in ($errText -split "`r?`n" | Where-Object { $_.Trim() } | Select-Object -First 20)) { Write-Output ('[stderr] ' + $errLine) }
        if ($proc.ExitCode -ne 0) { throw "Vendor installer exited with code $($proc.ExitCode)." }
        Write-Output 'Vendor installer finished successfully.'
    }

    if ($op -eq 'check') {
        Write-Output '[DWSTEP:verify] Verifying Windows remote session'
        Write-Output "WinRM connected to $env:COMPUTERNAME as $env:USERNAME."
        $os = Get-CimInstance Win32_OperatingSystem
        Write-Output "Operating system: $($os.Caption); architecture: $($os.OSArchitecture)"
        Write-Output "Memory (GB): $([math]::Round($os.TotalVisibleMemorySize / 1MB, 1))"
        $identity = [Security.Principal.WindowsIdentity]::GetCurrent()
        $principal = [Security.Principal.WindowsPrincipal]::new($identity)
        if (-not $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) { throw 'Remote account must have administrator rights.' }
        Write-Output 'Administrator rights verified. Run the vendor checks-engine and review manual prerequisites separately.'
        return
    }
    if ($op -eq 'upgrade-inspect') {
        $inspect=[ScriptBlock]::Create([Text.Encoding]::UTF8.GetString([Convert]::FromBase64String('__UPGRADE_PREFLIGHT__')))
        $info=& $inspect $c
        Write-Output ('[DWUPGRADE]'+($info | ConvertTo-Json -Compress))
        return
    }
    if ($op -eq 'secrets') {
        $path = [string]$c.secrets_path
        if (-not (Test-Path -LiteralPath $path -PathType Leaf)) { throw '[CREDENTIAL_FILE_MISSING] No credential export exists at the recorded path.' }
        if ((Get-Item -LiteralPath $path).Length -gt 1048576) { throw 'secrets.json exceeds the supported size.' }
        $text = [IO.File]::ReadAllText($path)
        Write-Output ('[DWSECRETS]' + [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes($text)))
        return
    }

    if ($op -eq 'verify') {
        # Read-only inspection: nothing is changed on the VM.
        $failures = [System.Collections.Generic.List[string]]::new()
        $warnings = [System.Collections.Generic.List[string]]::new()
        $tally = @{ passes = 0 }
        $expectRemoved = ([string]$c.expect -eq 'removed')
        function Add-Pass([string]$text) { $tally.passes++; Write-Output "[PASS] $text" }
        function Add-Fail([string]$text) { $failures.Add($text); Write-Output "[FAIL] $text" }
        function Add-Warn([string]$text) { $warnings.Add($text); Write-Output "[WARN] $text" }
        Write-Output "[DWSTEP:inspect] Inspecting $env:COMPUTERNAME; expecting DoseWatch to be $($c.expect)"

        $root = [IO.Path]::GetFullPath([string]$c.install_root)
        if (Test-Path -LiteralPath $root) {
            $children = @(Get-ChildItem -LiteralPath $root -Force -ErrorAction SilentlyContinue | Select-Object -First 8 -ExpandProperty Name)
            if ($expectRemoved) { Add-Fail "Install root still exists: $root (contains: $($children -join ', '))" } else { Add-Pass "Install root exists: $root" }
        } else {
            if ($expectRemoved) { Add-Pass "Install root is gone: $root" } else { Add-Fail "Install root is missing: $root" }
        }
        foreach ($folder in @($c.check_paths)) {
            if ([string]::IsNullOrWhiteSpace([string]$folder)) { continue }
            if (Test-Path -LiteralPath $folder) {
                if ($expectRemoved) { Add-Fail "Folder still exists: $folder" } else { Add-Pass "Folder exists: $folder" }
            } else {
                if ($expectRemoved) { Add-Pass "Folder is gone: $folder" } else { Add-Warn "Folder not found: $folder" }
            }
        }

        $serviceNames = @('WildFlySL','WildFlyDW','GE_DataLink_Dicom_Listener_1','GE_DataLink_Dicom_Listener_2','GE_DataLink_Dicom_Listener_3',
            'GE_DataLink_Stow_Listener_1','GE_DataLink_Message_Broker','DW Monitoring','GE_SkinDoseMap_UI','GE_ADVANCED_LOGS',
            'GE_DataLink','GE_DoseWatch','GE_DMS','GE_ESB','GE Monitoring - Collector','GE Monitoring - Prometheus',
            'GE_DataLink_Pixel_Data_Dicom_Listener','GE_DW_OpenBao','GE_Manual_Entry','GE_ObjectiveIQ',
            'GE_RabbitMQ_Broker','GE_Media_Access','GE_Media_Management','mysql56','MariaDB','GE Dose DB')
        $found = @(Get-CimInstance Win32_Service | Where-Object { $_.Name -in $serviceNames })
        if ($expectRemoved) {
            if ($found.Count -eq 0) { Add-Pass 'No DoseWatch, DataLink or database services are registered.' }
            foreach ($svc in $found) { Add-Fail "Service still registered: $($svc.Name) ($($svc.State))" }
        } else {
            if ($found.Count -eq 0) { Add-Fail 'No DoseWatch services are registered.' }
            foreach ($svc in $found) {
                if ($svc.State -eq 'Running') { Add-Pass "Service running: $($svc.Name)" } else { Add-Warn "Service not running: $($svc.Name) ($($svc.State))" }
            }
        }

        $uninstallKeys = @('HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\*', 'HKLM:\SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall\*')
        $products = @(Get-ItemProperty -Path $uninstallKeys -ErrorAction SilentlyContinue |
            Where-Object { $_.DisplayName -match '^MariaDB\s+10\.11|DoseWatch|SerphyDose' } | Select-Object -ExpandProperty DisplayName -Unique)
        if ($expectRemoved) {
            if ($products.Count -eq 0) { Add-Pass 'No DoseWatch or MariaDB 10.11 entries in installed programs.' }
            foreach ($product in $products) { Add-Fail "Installed program entry remains: $product" }
        } else {
            if ($products.Count -eq 0) { Add-Warn 'No DoseWatch entry found in installed programs.' }
            foreach ($product in $products) { Add-Pass "Installed program entry: $product" }
        }

        $variableNames = @('DW_ERLANG_HOME','ESB_HOST','ESB_PORT','OBSERVABILITY_LOCATION','GE_DOSEVAULT_TRUSTSTORE_PASSWORD','GE_BAO_STATIC_KEY',
            'GE_BAO_ROOT_TOKEN','GE_DW_SERIAL_NUMBER','GE_DW_SYSTEM_ID','GE_JMS_LOCAL_REPOSITORY','GE_SERVICES_FOLDER','GE_TESSERACT','GE_OPEN_BAO_CONNECTION_URL')
        $machineVariables = [Environment]::GetEnvironmentVariables('Machine').Keys
        $present = @($machineVariables | Where-Object { $_ -in $variableNames -or $_ -match '^GE_BAO_.*_SECRET_ID$|^GE_BAO_RECOVERY_KEY_\d+$' })
        if ($expectRemoved) {
            if ($present.Count -eq 0) { Add-Pass 'No DoseWatch machine environment variables remain.' }
            foreach ($name in $present) { Add-Fail "Machine environment variable remains: $name" }
        } else {
            if ($present.Count -gt 0) { Add-Pass "DoseWatch machine environment variables present: $($present.Count)" } else { Add-Warn 'No DoseWatch machine environment variables found.' }
        }

        $role = if ($c.role) { [string]$c.role } else { 'single' }
        $coreRole = $role -eq 'single' -or $role -like 'core-*'
        $linkRole = $role -eq 'single' -or $role -like 'link-*'
        $dbRole = $role -in @('single','database')
        $dwPort = if ($c.dw_port) { [int]$c.dw_port } else { 8080 }
        $dlPort = if ($c.dl_port) { [int]$c.dl_port } else { 9080 }
        $dbPort = if ($c.db_port) { [int]$c.db_port } else { 3306 }
        $ports = if ($expectRemoved) { @($dwPort,$dlPort,$dbPort) } else { @($(if ($coreRole) {$dwPort}),$(if ($linkRole) {$dlPort}),$(if ($dbRole) {$dbPort})) | Where-Object {$_} }
        foreach ($port in $ports) {
            $listening = @(Get-NetTCPConnection -State Listen -LocalPort $port -ErrorAction SilentlyContinue).Count -gt 0
            if ($expectRemoved) {
                if ($listening) { Add-Fail "Port $port is still listening." } else { Add-Pass "Port $port is not listening." }
            } else {
                if ($listening) { Add-Pass "Port $port is listening." } else { Add-Fail "Required port $port is not listening." }
            }
        }
        if (-not $expectRemoved) {
            foreach ($web in @(@{on=$coreRole;server='DWWildFly';ear='SerphyDose.ear';path='DoseWatch';port=$dwPort},
                              @{on=$linkRole;server='SLWildFly';ear='SerphyLink.ear';path='SerphyLink';port=$dlPort})) {
                if (-not $web.on) { continue }
                $deployment = Join-Path $root ('servers\' + $web.server + '\standalone\deployments\' + $web.ear)
                if (Test-Path -LiteralPath ($deployment + '.deployed')) { Add-Pass "$($web.path) deployment completed." }
                elseif (Test-Path -LiteralPath ($deployment + '.failed')) { Add-Fail "$($web.path) deployment failed; inspect the application log." }
                else { Add-Fail "$($web.path) deployment has not completed." }
                $scheme = if ($c.https) { 'https' } else { 'http' }
                $webHost = if ($c.https) { $c.host } else { 'localhost' }
                try {
                    $response = Invoke-WebRequest -Uri "${scheme}://${webHost}:$($web.port)/$($web.path)/" -UseBasicParsing -TimeoutSec 10 -ErrorAction Stop
                    if ([int]$response.StatusCode -ge 200 -and [int]$response.StatusCode -lt 400) { Add-Pass "$($web.path) returned HTTP $($response.StatusCode)." }
                    else { Add-Fail "$($web.path) did not return a successful HTTP response." }
                } catch { Add-Fail "$($web.path) web page is not ready; inspect the application log." }
            }
        }

        Write-Output "[DWSTEP:report] $($tally.passes) passed, $($warnings.Count) warning(s), $($failures.Count) failed"
        if ($failures.Count -gt 0) { throw "Verification failed: $($failures.Count) check(s) did not match the expected '$($c.expect)' state." }
        Write-Output "Verification passed: the VM matches the expected '$($c.expect)' state."
        return
    }

    function Expand-CheckpointPackage([string]$archive,[string]$destination,[string]$stageFolder) {
        $prefix=[IO.Path]::GetFullPath($stageFolder).TrimEnd('\')+'\'
        $resolved=[IO.Path]::GetFullPath($destination)
        if(-not $resolved.StartsWith($prefix,[StringComparison]::OrdinalIgnoreCase)){throw 'Extraction must stay inside the operation staging folder.'}
        if((Test-Path -LiteralPath $destination) -and ((Get-Item -LiteralPath $destination -Force).Attributes -band [IO.FileAttributes]::ReparsePoint)){throw 'Extraction cannot replace a junction.'}
        @{url_hash=(Get-UrlHash ([string]$c.zip_url));zip_bytes=(Get-Item -LiteralPath $archive).Length;downloaded=$true;complete=$false;created=(Get-Date).ToString('s')} |
            ConvertTo-Json | Set-Content -LiteralPath (Join-Path $stageFolder 'package-info.json') -Encoding UTF8
        if(Test-Path -LiteralPath $destination){
            $backup=Join-Path $stageFolder ('package.previous-'+[guid]::NewGuid().ToString('N'))
            if(-not ([IO.Path]::GetFullPath($backup)).StartsWith($prefix,[StringComparison]::OrdinalIgnoreCase)){throw 'Invalid package backup path.'}
            Move-Item -LiteralPath $destination -Destination $backup -ErrorAction Stop
            Write-Output "Previous extracted files retained at $backup"
        }
        Expand-Archive -LiteralPath $archive -DestinationPath $destination -Force
        $previousSecrets=@(Get-ChildItem -LiteralPath $stageFolder -Directory -Filter 'package.previous-*' -ErrorAction SilentlyContinue | Sort-Object LastWriteTime -Descending | Where-Object {
            -not ($_.Attributes -band [IO.FileAttributes]::ReparsePoint) -and (Test-Path -LiteralPath (Join-Path $_.FullName 'secrets.json') -PathType Leaf)
        } | Select-Object -First 1)
        if($previousSecrets.Count){Copy-Item -LiteralPath (Join-Path $previousSecrets[0].FullName 'secrets.json') -Destination (Join-Path $destination 'secrets.json') -Force;Write-Output 'Existing generated credentials retained after extraction.'}
        @{url_hash=(Get-UrlHash ([string]$c.zip_url));zip_bytes=(Get-Item -LiteralPath $archive).Length;downloaded=$true;complete=$true;created=(Get-Date).ToString('s')} |
            ConvertTo-Json | Set-Content -LiteralPath (Join-Path $stageFolder 'package-info.json') -Encoding UTF8
    }
    if ($op -eq 'install') {
        if($c.installation_mode -eq 'upgrade' -and $c.resume_from -notin @('database','secrets','cleanup')){
            $inspect=[ScriptBlock]::Create([Text.Encoding]::UTF8.GetString([Convert]::FromBase64String('__UPGRADE_PREFLIGHT__')))
            $upgradeInfo=& $inspect $c -ValidateTarget
            Write-Output ('Upgrade preflight: installed '+$upgradeInfo.version+' -> target '+$c.upgrade_target_version+'. Existing installation retained.')
        }
        if ($c.resume_from -in @('database','secrets','cleanup')) {
            $root = [IO.Path]::GetFullPath($c.install_root)
            if (-not (Test-Path -LiteralPath (Join-Path $root '.install4j\files.log') -PathType Leaf)) { throw 'Cannot resume: the vendor installation is incomplete.' }
            $resumeRole=if($c.role){[string]$c.role}else{'single'}
            $requiredDeployments=@()
            if($resumeRole -eq 'single' -or $resumeRole -like 'core-*'){$requiredDeployments+='servers\DWWildFly\standalone\deployments\SerphyDose.ear.deployed'}
            if($resumeRole -eq 'single' -or $resumeRole -like 'link-*'){$requiredDeployments+='servers\SLWildFly\standalone\deployments\SerphyLink.ear.deployed'}
            foreach($required in $requiredDeployments){if(-not(Test-Path -LiteralPath (Join-Path $root $required) -PathType Leaf)){throw 'Cannot resume post-install steps: application deployment has not completed. Resume the vendor installation first.'}}
            $package = if ($c.secrets_path) { Split-Path -Parent $c.secrets_path } else {
                @(Get-ChildItem -LiteralPath $c.staging_dir -Directory -ErrorAction SilentlyContinue | Sort-Object LastWriteTime -Descending | ForEach-Object {
                    $candidate=Join-Path $_.FullName 'package'
                    if ((Test-Path -LiteralPath (Join-Path $candidate 'secrets.json') -PathType Leaf) -or @(Get-ChildItem -LiteralPath $candidate -Filter 'DW_windows*.exe' -File -ErrorAction SilentlyContinue).Count) { $candidate }
                } | Select-Object -First 1)[0]
            }
            if (-not $package -or -not(Test-Path -LiteralPath $package -PathType Container)) { throw 'The original installer folder is required for a post-install retry. No package was downloaded or removed.' }
            $stage=Split-Path -Parent $package
            $secretsPath=Join-Path $package 'secrets.json'
            $installer=Get-ChildItem -LiteralPath $package -Filter 'DW_windows*.exe' -File | Select-Object -First 1
            if (-not $installer) { throw 'The original DW installer folder could not be identified.' }
            if($installer.BaseName -match '^DW_windows-x64[_-](\d+(?:[._]\d+){2,3})$'){$c | Add-Member NoteProperty detected_version ($Matches[1].Replace('_','.')) -Force}
            if(-not(Test-Path -LiteralPath $secretsPath -PathType Leaf) -and -not($c.detected_version -match '^\d+\.\d+\.\d+(?:\.\d+)?$' -and [version]$c.detected_version -le [version]'3.4.3.65535')){throw '[CREDENTIAL_FILE_MISSING] The original installer credential export is required for this version.'}
            Write-Output 'Retrying selected post-install steps using the existing installer folder. No download, extraction, cleanup or vendor installation.'
        } else {
        Write-Output '[DWSTEP:tools] Preparing VM and selected tools'
        $stageBase = [IO.Path]::GetFullPath($c.staging_dir)
        $root = [IO.Path]::GetFullPath($c.install_root)
        New-Item -ItemType Directory -Path $stageBase -Force | Out-Null
        $stage = Join-Path $stageBase ('DoseWatch-' + [guid]::NewGuid().ToString('N'))
        New-Item -ItemType Directory -Path $stage -Force | Out-Null
        $c | Add-Member -NotePropertyName diagnostic_dir -NotePropertyValue (Join-Path $stageBase ('Diagnostics\' + [guid]::NewGuid().ToString('N'))) -Force
        $selectedTools = @()
        if ($c.resume_from -in @('prepare','connect','tools',$null,'')) {
            if ($c.install_chrome) { $selectedTools += 'Google.Chrome' }
            if ($c.install_heidisql) { $selectedTools += 'HeidiSQL.HeidiSQL' }
            if ($c.install_notepadpp) { $selectedTools += 'Notepad++.Notepad++' }
        }
        if ($selectedTools.Count -gt 0) {
            $wingetCommand = Get-Command winget.exe -ErrorAction SilentlyContinue
            if (-not $wingetCommand) { throw 'WinGet is not available on the VM. Install/enable Microsoft App Installer, then retry.' }
            foreach ($packageId in $selectedTools) {
                Write-Output "Installing starting tool $packageId..."
                & $wingetCommand.Source install --exact --id $packageId --source winget --silent --accept-source-agreements --accept-package-agreements --disable-interactivity
                if ($LASTEXITCODE -ne 0) { throw "WinGet failed to install $packageId (exit $LASTEXITCODE)." }
            }
        }
        # Reuse a matching package already on the VM instead of downloading ~5 GB again.
        $reuseDir = $null
        if (-not $c.force_download) {
            $wantHash = Get-UrlHash ([string]$c.zip_url)
            foreach ($cand in @(Get-ChildItem -LiteralPath $stageBase -Directory -Force -ErrorAction SilentlyContinue | Where-Object { $_.Name -match '^DoseWatch-[0-9a-f]{32}$' -and $_.FullName -ne $stage } | Sort-Object LastWriteTime -Descending)) {
                if ($cand.Attributes -band [IO.FileAttributes]::ReparsePoint) { continue }
                $markerFile = Join-Path $cand.FullName 'package-info.json'
                if (-not (Test-Path -LiteralPath $markerFile)) { continue }
                try { $markerInfo = Get-Content -LiteralPath $markerFile -Raw | ConvertFrom-Json } catch { continue }
                $canExtract=$c.resume_from -in @('download','extract') -and $markerInfo.downloaded
                if ($markerInfo.url_hash -ne $wantHash -or (-not $markerInfo.complete -and -not $canExtract) -or (-not $canExtract -and -not (Test-Path -LiteralPath (Join-Path $cand.FullName 'package')))) { continue }
                $cachedZip=Join-Path $cand.FullName 'dosewatch-installer.zip'
                if (-not (Test-Path -LiteralPath $cachedZip -PathType Leaf) -or (Get-Item -LiteralPath $cachedZip).Length -ne [int64]$markerInfo.zip_bytes) { continue }
                if ($c.package_md5 -and (Get-FileHash -LiteralPath $cachedZip -Algorithm MD5).Hash -ine $c.package_md5) { Write-Output 'Cached ZIP failed the supplied MD5; it will not be reused.'; continue }
                if ($c.resume_from -in @('download','extract','configure','vendor')) { $reuseDir=$cand.FullName; break }
                # The URL points at "lastSuccessfulBuild", so confirm the server still serves a file of the same size.
                $remoteLength = -1
                try {
                    [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
                    $tls13Reuse = [Net.SecurityProtocolType]0
                    if ([Enum]::TryParse('Tls13', $true, [ref]$tls13Reuse)) { [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12 -bor $tls13Reuse }
                    if ($c.allow_untrusted_cert) {
                        if (-not ('DWTrustAll' -as [type])) {
                            Add-Type -TypeDefinition @"
using System.Net.Security;
using System.Security.Cryptography.X509Certificates;
public static class DWTrustAll {
    public static readonly RemoteCertificateValidationCallback Callback = delegate (object s, X509Certificate c, X509Chain ch, SslPolicyErrors e) { return true; };
}
"@
                        }
                        [Net.ServicePointManager]::ServerCertificateValidationCallback = [DWTrustAll]::Callback
                    }
                    $headRequest = [Net.HttpWebRequest]::Create($c.zip_url)
                    $headRequest.Method = 'HEAD'
                    $headRequest.Timeout = 30000
                    $headResponse = $headRequest.GetResponse()
                    $remoteLength = [int64]$headResponse.ContentLength
                    $headResponse.Close()
                } catch { Write-Output ('Could not check the package size on the server (' + ($_.Exception.Message -replace '\s+', ' ') + '); a fresh download will be used to be safe.') }
                finally { [Net.ServicePointManager]::ServerCertificateValidationCallback = $null }
                if ($remoteLength -gt 0 -and $remoteLength -eq [int64]$markerInfo.zip_bytes) { $reuseDir = $cand.FullName; break }
                if ($remoteLength -gt 0) { Write-Output "The package on the VM ($($cand.Name)) differs from the server's current file; downloading a new copy." }
            }
        }
        if ($c.resume_from -in @('extract','configure','vendor') -and -not $reuseDir) { throw 'The original complete cached package is required for this checkpoint. Resume from Download if the package needs to be retrieved again.' }
        $reused = [bool]$reuseDir
        if ($reused) {
            Remove-Item -LiteralPath $stage -Recurse -Force -ErrorAction SilentlyContinue
            $stage = $reuseDir
            Write-Output "Found the same package already on the VM ($stage). Reusing it: no download, no extraction."
        }
        $zip = Join-Path $stage 'dosewatch-installer.zip'
        $package = Join-Path $stage 'package'
        $plannedSecrets = if ($c.secrets_path) { [string]$c.secrets_path } else { Join-Path $package 'secrets.json' }
        Write-Output ('[DWARTIFACTS]' + (@{download_file=$zip;extraction_dir=$package;secrets_file=$plannedSecrets;secrets_state='pending'} | ConvertTo-Json -Compress))
        if ($reused) {
            Write-Output '[DWSTEP:download] Reusing the package already on the VM (no download)'
            Write-Output '[DWPROGRESS:download:100:reused from the VM]'
            if($c.resume_from -eq 'extract' -or -not $markerInfo.complete){
                Write-Output '[DWSTEP:extract] Retrying extraction from the verified cached ZIP'
                Expand-CheckpointPackage $zip $package $stage
            }else{Write-Output '[DWSTEP:extract] Reusing the extracted package'}
        } else {
        Write-Output 'Downloading DoseWatch ZIP on the VM...'
        Write-Output '[DWSTEP:download] Downloading and checking package'
        $protocols = [Net.SecurityProtocolType]::Tls12
        $tls13 = [Net.SecurityProtocolType]0
        if ([Enum]::TryParse('Tls13', $true, [ref]$tls13)) { $protocols = $protocols -bor $tls13 }
        [Net.ServicePointManager]::SecurityProtocol = $protocols
        if ($c.allow_untrusted_cert) {
            Write-Output 'WARNING: certificate validation is disabled for this package download only (opt-in).'
            # A PowerShell scriptblock cannot serve as this callback (no runspace on the network thread); compile a C# delegate.
            if (-not ('DWTrustAll' -as [type])) {
                Add-Type -TypeDefinition @"
using System.Net.Security;
using System.Security.Cryptography.X509Certificates;
public static class DWTrustAll {
    public static readonly RemoteCertificateValidationCallback Callback = delegate (object s, X509Certificate c, X509Chain ch, SslPolicyErrors e) { return true; };
}
"@
            }
            [Net.ServicePointManager]::ServerCertificateValidationCallback = [DWTrustAll]::Callback
        }
        # The progress bar makes Windows PowerShell 5.1 download multi-GB files many times slower.
        $ProgressPreference = 'SilentlyContinue'
        $downloadTimer = [Diagnostics.Stopwatch]::StartNew()
        try {
            $request = [Net.HttpWebRequest]::Create($c.zip_url)
            $request.Timeout = 60000
            $request.ReadWriteTimeout = 300000
            $response = $request.GetResponse()
            try {
                $total = [int64]$response.ContentLength
                $inStream = $response.GetResponseStream()
                $outStream = [IO.File]::Create($zip)
                try {
                    $buffer = New-Object byte[] 1048576
                    $received = [int64]0
                    $lastReport = [DateTime]::UtcNow.AddSeconds(-10)
                    while (($read = $inStream.Read($buffer, 0, $buffer.Length)) -gt 0) {
                        $outStream.Write($buffer, 0, $read)
                        $received += $read
                        if (([DateTime]::UtcNow - $lastReport).TotalSeconds -ge 3) {
                            $lastReport = [DateTime]::UtcNow
                            $pct = if ($total -gt 0) { [math]::Min(100, [int][math]::Floor($received * 100 / $total)) } else { 0 }
                            Write-Output ("[DWPROGRESS:download:{0}:{1} of {2} GB]" -f $pct, [math]::Round($received / 1GB, 2), $(if ($total -gt 0) { [math]::Round($total / 1GB, 2) } else { '?' }))
                        }
                    }
                    Write-Output "[DWPROGRESS:download:100:$([math]::Round($received / 1GB, 2)) GB]"
                } finally { $outStream.Dispose(); $inStream.Dispose() }
            } finally { $response.Close() }
            $sizeGb = [math]::Round((Get-Item -LiteralPath $zip).Length / 1GB, 2)
            Write-Output "Downloaded $sizeGb GB in $([math]::Round($downloadTimer.Elapsed.TotalMinutes, 1)) minutes."
        }
        catch {
            # Connection diagnostics (no credentials): name resolution, port reachability, proxy and TLS settings on the VM.
            try {
                $uri = [Uri]$c.zip_url
                Write-Output "Download failed: $($_.Exception.Message -replace '\s+', ' ')"
                Write-Output "Diagnostics for $($uri.Host):"
                try { Write-Output ('  DNS: ' + ((Resolve-DnsName $uri.Host -Type A -ErrorAction Stop | Where-Object IPAddress | Select-Object -ExpandProperty IPAddress) -join ', ')) } catch { Write-Output "  DNS: lookup failed ($($_.Exception.Message))" }
                $tcp = Test-NetConnection -ComputerName $uri.Host -Port 443 -WarningAction SilentlyContinue
                Write-Output "  TCP 443 reachable: $($tcp.TcpTestSucceeded)"
                Write-Output ('  WinHTTP proxy: ' + ((netsh winhttp show proxy) -join ' ').Trim())
                Write-Output ('  IE/system proxy: ' + (Get-ItemProperty 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Internet Settings' -ErrorAction SilentlyContinue).ProxyServer)
                Write-Output "  Offered TLS protocols: $([Net.ServicePointManager]::SecurityProtocol)"
            } catch { Write-Output 'Could not collect connection diagnostics.' }
            throw
        }
        finally { [Net.ServicePointManager]::ServerCertificateValidationCallback = $null }
        if ($c.package_md5) {
            if ((Get-FileHash -LiteralPath $zip -Algorithm MD5).Hash -ine $c.package_md5) { throw 'Package MD5 mismatch. Installation stopped.' }
            Write-Output 'Package MD5 verified.'
        } else { Write-Output 'Package checksum not supplied: package integrity has not been verified.' }
        @{url_hash=(Get-UrlHash ([string]$c.zip_url));zip_bytes=(Get-Item -LiteralPath $zip).Length;downloaded=$true;complete=$false;created=(Get-Date).ToString('s')} |
            ConvertTo-Json | Set-Content -LiteralPath (Join-Path $stage 'package-info.json') -Encoding UTF8
        Write-Output '[DWSTEP:extract] Extracting installer'
        Expand-CheckpointPackage $zip $package $stage
        }
        $dwExpectedBytes = [int64](Get-ChildItem -LiteralPath $package -Recurse -File -Force -ErrorAction SilentlyContinue | Measure-Object Length -Sum).Sum
        $vars = @(Get-ChildItem -LiteralPath $package -Filter '*.varfile' -File -Recurse)
        if ($vars.Count -ne 1) { throw "Expected exactly one .varfile; found $($vars.Count)." }
        $varfile = $vars[0]
        if ($reused) {
            # A reused package holds a response file edited by an earlier run; start again from the saved original.
            $originalBackup = Get-ChildItem -LiteralPath $varfile.DirectoryName -Filter ($varfile.Name + '.bak-*') -File -ErrorAction SilentlyContinue | Sort-Object LastWriteTime | Select-Object -First 1
            if ($originalBackup) { Copy-Item -LiteralPath $originalBackup.FullName -Destination $varfile.FullName -Force; Write-Output 'Restored the original response file from its backup before editing it again.' }
        }
        Write-Output '[DWSTEP:configure] Preparing role-specific response file'
        $content = [IO.File]::ReadAllText($varfile.FullName)
        Copy-Item -LiteralPath $varfile.FullName -Destination ($varfile.FullName + '.bak-' + (Get-Date -Format yyyyMMdd-HHmmss))
        if($c.installation_mode -eq 'upgrade'){
            $content=Set-VarValue $content 'general.installLocation' ([IO.Path]::GetPathRoot($root).TrimEnd('\'))
            foreach($key in @('DB.install','dosewatch.install','serphylink.install','dosewatch.slaveServer','serphylink.slaveServer')){
                if($c.managed_varfile -and $c.managed_varfile.PSObject.Properties[$key]){$content=Set-VarValue $content $key ([string]$c.managed_varfile.$key)}
            }
            Write-Output 'Upgrade response file selects the existing root and server role. Existing data directories, identity and component configuration are handled by the vendor update wizard.'
        }else{
        # DRIVE-REPLACE-BEGIN
        if (($c.replace_drives -ne $false) -and ($null -eq $c.map_package_drives_to_c -or $c.map_package_drives_to_c)) {
            $script:driveReplacementCount = 0
            # Map drive paths in active settings, without changing passwords,
            # comments, or identifiers that merely happen to contain D: or E:.
            $content = [Regex]::Replace($content, '(?m)^([ \t]*[^#!\r\n=]+[ \t]*=[ \t]*)([^\r\n]*)', [System.Text.RegularExpressions.MatchEvaluator]{
                param($setting)
                if ($setting.Groups[1].Value -match '(?i)password|secret|token|license') { return $setting.Value }
                $script:driveReplacementCount += [Regex]::Matches($setting.Groups[2].Value, '(?i)(?<![A-Za-z0-9])[DE](\\?):(?=[\\/]|$)').Count
                $mapped = [Regex]::Replace($setting.Groups[2].Value, '(?i)(?<![A-Za-z0-9])[DE](\\?):(?=[\\/]|$)', 'C$1:')
                return $setting.Groups[1].Value + $mapped
            })
            Write-Output "Drive mapping replaced $script:driveReplacementCount D:/E: drive reference(s)."
        }
        # DRIVE-REPLACE-END
        $content = Set-VarValue $content 'general.systemId' $c.system_id
        $installDrive = [IO.Path]::GetPathRoot($root).TrimEnd('\')
        $content = Set-VarValue $content 'general.installLocation' $installDrive
        $content = Set-VarValue $content 'DB.dataDirLocation' $c.data_dir
        $content = Set-VarValue $content 'DB.myIniLocation' $c.data_dir
        $content = Set-VarValue $content 'microService.deadLetterDirectory' $c.jms_dir
        $content = Set-VarValue $content 'microService.esbDeadLetterDirectory' $c.esb_dir
        if (-not [string]::IsNullOrWhiteSpace($c.serial_number)) { $content = Set-VarValue $content 'general.serialNo' $c.serial_number }
        foreach ($line in ([string]$c.varfile_overrides -split "`r?`n")) {
            $line = $line.Trim()
            if (-not $line -or $line.StartsWith('#')) { continue }
            $equals = $line.IndexOf('=')
            if ($equals -lt 1) { throw "Invalid varfile override '$line'; expected key=value." }
            $key = $line.Substring(0, $equals).Trim()
            $value = $line.Substring($equals + 1).Trim()
            if ($key -in @('general.systemId', 'general.installLocation', 'general.serialNo', 'DB.dataDirLocation', 'DB.myIniLocation', 'microService.deadLetterDirectory', 'microService.esbDeadLetterDirectory') -or ($c.managed_varfile -and $c.managed_varfile.PSObject.Properties[$key])) { throw 'Use the dedicated topology or configuration fields for managed response-file keys.' }
            $content = Set-VarValue $content $key $value
        }
        if ($c.managed_varfile) {
            foreach ($property in $c.managed_varfile.PSObject.Properties) { $content = Set-VarValue $content $property.Name ([string]$property.Value) }
        }
        }
        [IO.File]::WriteAllText($varfile.FullName, $content, [Text.UTF8Encoding]::new($false))
        Write-Output ".varfile prepared: $($varfile.FullName)"
        $installers = @(Get-ChildItem -LiteralPath $package -Filter 'DW_windows-x64*.exe' -File -Recurse)
        if ($installers.Count -ne 1) { throw "Expected one DW_windows-x64*.exe; found $($installers.Count)." }
        $installer = $installers[0]
        $actualSecrets = if ($c.secrets_path) { [string]$c.secrets_path } else { Join-Path $installer.DirectoryName 'secrets.json' }
        Write-Output ('[DWARTIFACTS]' + (@{installer_file=$installer.FullName;secrets_file=$actualSecrets;secrets_state='pending'} | ConvertTo-Json -Compress))
        $detectedVersion = $null
        if ($installer.BaseName -match '^DW_windows-x64[_-](\d+(?:[._]\d+){2,3}(?:[-+][A-Za-z0-9][A-Za-z0-9._-]*)?)$') {
            $detectedVersion = $Matches[1].Replace('_', '.')
        } else {
            $info = [Diagnostics.FileVersionInfo]::GetVersionInfo($installer.FullName)
            if ($info.ProductName -match 'DoseWatch' -and $info.ProductVersion -match '^\d+(?:\.\d+){2,3}(?:[-+][A-Za-z0-9][A-Za-z0-9._-]*)?$') {
                $detectedVersion = $info.ProductVersion
            }
        }
        $c | Add-Member -NotePropertyName detected_version -NotePropertyValue $detectedVersion -Force
        if ($detectedVersion) { Write-Output "[DWVERSION]$detectedVersion" }
        else {
            Write-Output '[DWVERSION]unknown'
            Write-Output 'Installer version could not be determined; no manual revision match is assumed.'
        }
        if($c.installation_mode -eq 'upgrade' -and $c.detected_version -ne $c.upgrade_target_version){throw '[UPGRADE_PACKAGE_MISMATCH] Extracted installer version does not match the reviewed target. The vendor installer was not started.'}
        if ($varfile.BaseName -cne $installer.BaseName -or $varfile.DirectoryName -ine $installer.DirectoryName) { throw 'The .varfile must be beside the vendor executable and have exactly the same base name (manual section 6.2).' }
        if ($c.resume_from -in @('database','secrets')) {
            if (-not (Test-Path -LiteralPath (Join-Path $root '.install4j\files.log') -PathType Leaf)) { throw 'Cannot resume post-install steps: the vendor installation is incomplete. Retry the vendor installer first.' }
            Write-Output 'Resuming post-install steps; the vendor installer will not run again.'
        } else {
        $task = 'DWInstall-' + [guid]::NewGuid().ToString('N')
        $runner = Join-Path $stage 'run-dw-installer.ps1'
        $marker = Join-Path $stage 'install-exit.txt'
        Remove-Item -LiteralPath $marker -Force -ErrorAction SilentlyContinue
        $runnerContent = @"
`$ErrorActionPreference = 'Stop'
try { Set-Clipboard -Value $(Quote-PS ([string]$c.license_key)) } catch {}
try {
    `$p = Start-Process -FilePath $(Quote-PS $installer.FullName) -WorkingDirectory $(Quote-PS $installer.DirectoryName) -Wait -PassThru
    try { Set-Clipboard -Value '' } catch {}
    Set-Content -LiteralPath $(Quote-PS $marker) -Value `$p.ExitCode
} catch {
    try { Set-Clipboard -Value '' } catch {}
    Set-Content -LiteralPath $(Quote-PS $marker) -Value 1
    throw
}
"@
        Set-Content -LiteralPath $runner -Value $runnerContent -Encoding UTF8
        $runAs = $c.username
        if ($runAs.StartsWith('.\')) { $runAs = $env:COMPUTERNAME + '\' + $runAs.Substring(2) }
        $fileAcl = Get-Acl -LiteralPath $runner
        $fileAcl.SetAccessRuleProtection($true, $false)
        $rights = [System.Security.AccessControl.FileSystemRights]::FullControl
        $allow = [System.Security.AccessControl.AccessControlType]::Allow
        foreach ($sidText in @('S-1-5-18', 'S-1-5-32-544')) {
            $sid = [System.Security.Principal.SecurityIdentifier]::new($sidText)
            $fileAcl.AddAccessRule([System.Security.AccessControl.FileSystemAccessRule]::new($sid, $rights, $allow))
        }
        $userSid = ([System.Security.Principal.NTAccount]::new($runAs)).Translate([System.Security.Principal.SecurityIdentifier])
        $fileAcl.AddAccessRule([System.Security.AccessControl.FileSystemAccessRule]::new($userSid, $rights, $allow))
        Set-Acl -LiteralPath $runner -AclObject $fileAcl
        $started = Get-Date
        if ($c.unattended) {
            Write-Output 'Automatic install: unattended mode with the edited response file; existing installer files can be overwritten.'
            Write-Output '[DWSTEP:vendor] Running vendor installer unattended (no wizard)'
        } else {
            Write-Output 'License is staged to the VM clipboard for the installer UI. The installer will appear in the active RDP session.'
            Write-Output '[DWSTEP:vendor] Waiting for vendor wizard in RDP; complete all prompts and select Finish'
        }
        try { if ($c.unattended) {
            Install-MariaDbFromPackage $package $varfile.FullName
            $bootstrap = [ScriptBlock]::Create([Text.Encoding]::UTF8.GetString([Convert]::FromBase64String('__DB_BOOTSTRAP__')))
            & $bootstrap $varfile.FullName
            Invoke-ConsoleInstall $installer.FullName $varfile.FullName $c.install_root
        } else { Invoke-InteractiveTask $task $runner $marker $runAs $installer.DirectoryName $installer.FullName } }
        catch {
            # Show the vendor's own error logs (written beside the installer and in the temp folders) so the reason is visible here.
            try {
                $vendorLogs = @(Get-ChildItem -Path $installer.DirectoryName, $env:TEMP, (Join-Path $env:SystemRoot 'Temp') -Include 'install4jError*.log', 'i4j_log*' -File -ErrorAction SilentlyContinue |
                    Sort-Object LastWriteTime -Descending | Select-Object -First 2)
                foreach ($log in $vendorLogs) {
                    Write-Output "--- vendor log tail: $($log.FullName)"
                    Get-Content -LiteralPath $log.FullName -Tail 30 -ErrorAction SilentlyContinue | ForEach-Object { Write-Output ('    ' + $_) }
                }
                if (-not $vendorLogs) { Write-Output 'No vendor error log was found.' }
            } catch { Write-Output 'Could not read the vendor logs.' }
            throw
        }
        finally {
            Save-DwDiagnostics $true
            Stop-ScheduledTask -TaskName $task -ErrorAction SilentlyContinue
            Unregister-ScheduledTask -TaskName $task -Confirm:$false -ErrorAction SilentlyContinue
            Remove-Item -LiteralPath $runner -Force -ErrorAction SilentlyContinue
        }
        }
        }
        if (-not $c.cleanup_staging) { Write-Output "Package retained at $package" }
        if ($c.resume_from -ne 'cleanup') {
        $readiness=[ScriptBlock]::Create([Text.Encoding]::UTF8.GetString([Convert]::FromBase64String('__APPLICATION_READINESS__')))
        & $readiness $c
        $rootGrantApplied=$false
        Write-Output '[DWSTEP:database] Processing optional database configuration'
        $generatedSecretsPath = if ($c.secrets_path) { [string]$c.secrets_path } else { Join-Path $installer.DirectoryName 'secrets.json' }
        if ($c.apply_root_grant -and $c.use_generated_root_password -and (Test-Path -LiteralPath $generatedSecretsPath -PathType Leaf)) {
            $generated = Get-Content -LiteralPath $generatedSecretsPath -Raw | ConvertFrom-Json
            $roots = [System.Collections.Generic.List[object]]::new()
            Find-UserEntry $generated 'root' $roots
            if ($roots.Count -gt 0) { $c.current_root_password = [string]$roots[0].password }
        }
        if ($c.apply_root_grant -and $c.resume_from -ne 'secrets') {
            $mysql = $c.mysql_path
            if ([string]::IsNullOrWhiteSpace($mysql)) {
                $candidates = @()
                $searchRoots = @($root, $package)
                foreach ($programFiles in @($env:ProgramFiles, ${env:ProgramFiles(x86)})) {
                    if ($programFiles -and (Test-Path -LiteralPath $programFiles)) {
                        $searchRoots += Get-ChildItem -LiteralPath $programFiles -Directory -ErrorAction SilentlyContinue |
                            Where-Object { $_.Name -match '^(MariaDB|MySQL)' } | Select-Object -ExpandProperty FullName
                    }
                }
                foreach ($r in $searchRoots) {
                    if (Test-Path -LiteralPath $r) { $candidates += Get-ChildItem -LiteralPath $r -Filter mysql.exe -File -Recurse -ErrorAction SilentlyContinue | Select-Object -ExpandProperty FullName }
                }
                $candidates = @($candidates | Sort-Object -Unique)
                if ($candidates.Count -ne 1) { throw "Could not uniquely locate mysql.exe. Set its path in the tool and run install again." }
                $mysql = $candidates[0]
            }
            if (-not (Test-Path -LiteralPath $mysql -PathType Leaf)) { throw "mysql.exe not found: $mysql" }
            if ([IO.Path]::GetFileName($mysql) -ine 'mysql.exe') { throw 'Database client path must point to mysql.exe.' }
            $newPw = [string]$c.new_root_password
            $quoted = $newPw.Replace('\', '\\').Replace("'", "''")
            $sql = "CREATE USER IF NOT EXISTS 'root'@'%' IDENTIFIED BY '$quoted';`nALTER USER 'root'@'%' IDENTIFIED BY '$quoted';`nGRANT ALL PRIVILEGES ON *.* TO 'root'@'%' WITH GRANT OPTION;`nFLUSH PRIVILEGES;`n"
            $prior = $env:MYSQL_PWD
            try {
                if ([string]::IsNullOrEmpty([string]$c.current_root_password)) { Remove-Item Env:MYSQL_PWD -ErrorAction SilentlyContinue }
                else { $env:MYSQL_PWD = [string]$c.current_root_password }
                $sql | & $mysql --user=root "--host=$($c.mysql_host)" "--port=$($c.mysql_port)" --protocol=tcp --batch
                if ($LASTEXITCODE -ne 0) { throw "MySQL grant failed with exit code $LASTEXITCODE." }
            } finally {
                if ($null -eq $prior) { Remove-Item Env:MYSQL_PWD -ErrorAction SilentlyContinue } else { $env:MYSQL_PWD = $prior }
                $sql = $null; $quoted = $null; $newPw = $null
            }
            $rootGrantApplied=$true
            Write-Output 'root@% database grant applied.'
        }
        Write-Output '[DWSTEP:secrets] Loading installer credential export'
        $secretsPath = if ($c.secrets_path) { [string]$c.secrets_path } else { Join-Path $installer.DirectoryName 'secrets.json' }
        if (-not (Test-Path -LiteralPath $secretsPath -PathType Leaf)) {
            if($c.detected_version -match '^\d+\.\d+\.\d+(?:\.\d+)?$' -and [version]$c.detected_version -le [version]'3.4.3.65535'){
                Write-Output '[CREDENTIAL_EXPORT_UNAVAILABLE] DW 3.4.3 and earlier do not generate a credential export. Use application login credentials configured for this VM.'
            }else{throw '[CREDENTIAL_FILE_MISSING] The vendor did not produce the required credential export in the recorded installer folder.'}
        }
        if(Test-Path -LiteralPath $secretsPath -PathType Leaf){
            if(-not $c.preserve_generated_secrets){throw 'Changing the credential export does not change application passwords. Use DoseWatch password setup instead.'}
            Write-Output '[CREDENTIAL_EXPORT] Credential file is available; vendor application and OpenBao values are retained.'
            Write-Output ('[DWARTIFACTS]' + (@{secrets_file=$secretsPath;secrets_state='ready'} | ConvertTo-Json -Compress))
        }else{
            Write-Output ('[DWARTIFACTS]' + (@{secrets_file=$secretsPath;secrets_state='unavailable'} | ConvertTo-Json -Compress))
        }
        }
        Write-Output '[DWSTEP:cleanup] Finishing staging cleanup'
        if ($c.cleanup_staging) {
            Remove-Item -LiteralPath $stage -Recurse -Force -ErrorAction Stop
            $secretState = if (Test-Path -LiteralPath $secretsPath -PathType Leaf) { 'ready' } else { 'removed' }
            Write-Output ('[DWARTIFACTS]' + (@{staging_removed=$true;secrets_state=$secretState} | ConvertTo-Json -Compress))
        }
        return
    }

    if ($op -eq 'dictionary') {
        Write-Output '[DWSTEP:download] Staging dictionary update on the selected core VM'
        $base = [IO.Path]::GetFullPath([string]$c.staging_dir)
        $stage = Join-Path $base ('Dictionary-' + [guid]::NewGuid().ToString('N'))
        New-Item -ItemType Directory -Path $stage -Force | Out-Null
        $zip = Join-Path $stage 'dictionaries.zip'
        $package = Join-Path $stage 'package'
        Write-Output ('[DWARTIFACTS]' + (@{download_file=$zip;extraction_dir=$package} | ConvertTo-Json -Compress))
        $ProgressPreference = 'SilentlyContinue'
        [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
        Invoke-WebRequest -Uri $c.zip_url -OutFile $zip -UseBasicParsing
        Write-Output '[DWSTEP:extract] Verifying checksum and extracting dictionaries'
        if ((Get-FileHash -LiteralPath $zip -Algorithm MD5).Hash -ine $c.package_md5) { throw 'Dictionary package MD5 mismatch. No installer was started.' }
        Expand-Archive -LiteralPath $zip -DestinationPath $package -Force
        $executables = @(Get-ChildItem -LiteralPath $package -Filter 'DWD_windows-x64*.exe' -File -Recurse)
        if ($executables.Count -ne 1) { throw 'Expected exactly one DWD_windows-x64 dictionary installer in the package.' }
        $installer = $executables[0]
        Write-Output ('[DWARTIFACTS]' + (@{installer_file=$installer.FullName} | ConvertTo-Json -Compress))
        $runner = Join-Path $stage 'run-dictionary.ps1'
        $marker = Join-Path $stage 'dictionary-exit.txt'
        $runnerContent = @"
`$ErrorActionPreference = 'Stop'
try {
    `$p = Start-Process -FilePath $(Quote-PS $installer.FullName) -WorkingDirectory $(Quote-PS $installer.DirectoryName) -Wait -PassThru
    Set-Content -LiteralPath $(Quote-PS $marker) -Value `$p.ExitCode
} catch { Set-Content -LiteralPath $(Quote-PS $marker) -Value 1; throw }
"@
        Set-Content -LiteralPath $runner -Value $runnerContent -Encoding UTF8
        $runAs = [string]$c.username
        if ($runAs.StartsWith('.\')) { $runAs = $env:COMPUTERNAME + '\' + $runAs.Substring(2) }
        $task = 'DWDictionary-' + [guid]::NewGuid().ToString('N')
        $started = Get-Date
        Write-Output '[DWSTEP:vendor] Complete Next and Finish in the dictionary wizard through RDP'
        try { Invoke-InteractiveTask $task $runner $marker $runAs $installer.DirectoryName $installer.FullName }
        finally {
            Stop-ScheduledTask -TaskName $task -ErrorAction SilentlyContinue
            Unregister-ScheduledTask -TaskName $task -Confirm:$false -ErrorAction SilentlyContinue
            Remove-Item -LiteralPath $runner -Force -ErrorAction SilentlyContinue
        }
        Write-Output '[DWSTEP:report] Dictionary installer completed; verify dictionary versions in DoseWatch'
        Write-Output "Dictionary package retained at $package. No response varfile was used."
        return
    }
    if ($op -in @('tools', 'command')) {
        $maintenance = [ScriptBlock]::Create([Text.Encoding]::UTF8.GetString([Convert]::FromBase64String('__MAINTENANCE_SCRIPT__')))
        & $maintenance $c $op
        return
    }
    if ($op -eq 'uninstall') {
        $configured = [ScriptBlock]::Create([Text.Encoding]::UTF8.GetString([Convert]::FromBase64String('__UNINSTALL_SCRIPT__')))
        $options = @{
            InstallRoot = [string]$c.install_root
            UninstallerPath = [string]$c.uninstaller_path
            DataDisposition = [string]$c.data_disposition
            PreservePaths = [string[]]$c.data_paths
            ExternalDataPaths = [string[]]$c.external_data_paths
            RemoveDatabaseComponents = [bool]$c.remove_database_components
            RemoveLegacyComponents = [bool]$c.remove_legacy_components
            RemoveEnvironmentVariables = [bool]$c.remove_environment_variables
            Confirmation = [string]$c.confirmation
        }
        & $configured @options
        return
    }
}

$httpsOptions = New-PSSessionOption -OpenTimeout 15000 -OperationTimeout $operationTimeout -SkipCACheck -SkipCNCheck -SkipRevocationCheck
try {
    try {
        Invoke-Command -ComputerName $cfg.host -Credential $credential -Authentication Negotiate -SessionOption $sessionOptions -ScriptBlock $remoteBlock -ArgumentList $cfg, $operation -ErrorAction Stop
    } catch {
        # 0x8009030e is raised while opening the HTTP session (TrustedHosts/NTLM), before any remote command runs,
        # so retrying over the VM's HTTPS listener (5986) cannot repeat remote work.
        if ($_.Exception.Message -notmatch '0x8009030e') { throw }
        Write-Output 'HTTP WinRM (5985) could not authenticate from this PC; retrying over HTTPS (5986).'
        Invoke-Command -ComputerName $cfg.host -UseSSL -Credential $credential -Authentication Negotiate -SessionOption $httpsOptions -ScriptBlock $remoteBlock -ArgumentList $cfg, $operation -ErrorAction Stop
    }
} catch {
    Write-Error $_.Exception.Message
    exit 1
}
'''
    if payload.get('control_id') and operation != 'control':
        control = (ROOT / 'scripts' / 'controlled-runner.ps1').read_text(encoding='utf-8')
        injection = "\n$cfg | Add-Member -NotePropertyName runner_body -NotePropertyValue ([Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes($remoteBlock.ToString()))) -Force\n$remoteBlock = {\n" + control + "\n}\n"
        template = template.replace('\n$httpsOptions = ', injection + '\n$httpsOptions = ', 1)
    upgrade_source=base64.b64encode((ROOT/'scripts'/'upgrade-preflight.ps1').read_bytes()).decode('ascii') if operation in ('install','upgrade-inspect') else ''
    template=template.replace('__UPGRADE_PREFLIGHT__',upgrade_source)
    readiness_source=base64.b64encode((ROOT/'scripts'/'wait-application-ready.ps1').read_text(encoding='utf-8').replace('__DW_RECOVERY__',base64.b64encode((ROOT/'scripts'/'recover-dosewatch-service.ps1').read_bytes()).decode('ascii')).encode('utf-8')).decode('ascii') if operation=='install' else ''
    if operation == 'install':
        readiness_source=base64.b64encode((ROOT/'scripts'/'readiness-deadline.ps1').read_text(encoding='utf-8').replace('__READINESS_BODY__',readiness_source).encode('utf-8')).decode('ascii')
    template=template.replace('__APPLICATION_READINESS__',readiness_source)
    bootstrap_source = base64.b64encode((ROOT / 'scripts' / 'database-bootstrap.ps1').read_bytes()).decode('ascii') if operation == 'install' else ''
    watchdog_source = base64.b64encode((ROOT / 'scripts' / 'vendor-service-watchdog.ps1').read_bytes()).decode('ascii')
    template = template.replace('__DB_BOOTSTRAP__', bootstrap_source).replace('__SERVICE_WATCHDOG__', watchdog_source)
    uninstall_source = ""
    if operation == "uninstall":
        uninstall_source = base64.b64encode((ROOT / "scripts" / "uninstall-dosewatch-complete.ps1").read_bytes()).decode("ascii")
    maintenance_source = ""
    if operation in ("tools", "command"):
        maintenance_source = base64.b64encode((ROOT / "scripts" / "vm-maintenance.ps1").read_bytes()).decode("ascii")
    manual_source = base64.b64encode((ROOT / 'scripts' / 'manual-workflows.ps1').read_bytes()).decode('ascii') if operation in manual_workflows.ACTIONS else ''
    diagnostic_source = base64.b64encode((ROOT / 'scripts' / 'diagnostic-snapshot.ps1').read_bytes()).decode('ascii') if operation == 'install' or operation in manual_workflows.ACTIONS else ''
    package_probe = base64.b64encode(_PACKAGES_COMMAND.replace('__STAGE__',payload.get('staging_dir',r'C:\DWInstall').replace("'","''")).encode()).decode() if operation == 'packagecheck' else ''
    if operation == 'tools':
        template = template[:template.index('$httpsOptions = ')] + (ROOT / 'scripts' / 'utility-transport.ps1').read_text(encoding='utf-8')
    return template.replace("__PAYLOAD__", encoded).replace("__OPERATION__", operation).replace("__UNINSTALL_SCRIPT__", uninstall_source).replace("__MAINTENANCE_SCRIPT__", maintenance_source).replace('__MANUAL_SCRIPT__',manual_source).replace('__DIAGNOSTICS_SCRIPT__',diagnostic_source).replace('__PACKAGE_PROBE__',package_probe)


def _create_jobs(operation: str, payloads: list[dict], parallelism: int = 1, stop_on_failure: bool = False) -> dict:
    if PREVIEW_READ_ONLY and (operation not in ('check','verify','readiness','audit','dbconfig','packagecheck') or any(p.get('apply') for p in payloads)):
        raise HTTPException(409,'This isolated preview cannot change VMs. Use the managed tool after its active operation has finished and the update has been loaded.')
    batch_id = uuid.uuid4().hex[:12]
    hosts = [p["host"].casefold().rstrip(".") for p in payloads]
    if len(set(hosts)) != len(hosts):
        raise HTTPException(422, "Each VM must appear only once in an operation.")
    if any(not p.get('read_only',operation in ('check','verify','packagecheck')) for p in payloads):
        for host in hosts:
            previous=next((j for j in vm_history.history(host) if not j.get('read_only') and j.get('operation') in ('install','uninstall','tools','command','dictionary')),None)
            if previous and (previous['status'] in job_controls.ACTIVE or (previous['status']=='interrupted' and not previous.get('process_checked_at'))):
                raise HTTPException(409,'Refresh the previous interrupted operation on '+host+' before starting new VM changes.')
    with _JOBS_LOCK:
        # Read-only operations (connection check, verify) never change the VM, so they may run beside a long install
        # to show its state; they also do not block a later install/uninstall.
        read_only = ("check", "verify", "packagecheck")
        # Read-only operations conflict only with other read-only ones; writes conflict only with other writes.
        incoming_read_only = all(p.get('read_only', operation in read_only) for p in payloads)
        active = {j["host"].casefold().rstrip(".") for j in _JOBS.values()
                  if j["status"] in job_controls.ACTIVE and (j.get('read_only',j.get('operation') in read_only) == incoming_read_only)}
        if active.intersection(hosts):
            raise HTTPException(409, "A selected VM already has an operation queued or running.")
        ids = []
        for payload in payloads:
            job_id = uuid.uuid4().hex[:12]
            ids.append(job_id)
            controlled = not payload.get('read_only', operation in read_only) and operation != 'reboot'
            if controlled: payload['control_id'] = job_id
            _JOBS[job_id] = {
                "id": job_id, "batch_id": batch_id, "host": payload["host"],
                "role": payload.get("role", "single"),
                "operation": operation, "status": "queued", "progress": 0,
                "read_only": bool(payload.get('read_only', operation in read_only)),
                "controlled": controlled, "windows_username": payload.get('username',''),
                "resume_settings": job_controls.public_settings(payload) if operation == 'install' else {},
                "resume_step": payload.get('resume_from','prepare') if operation=='install' else None,
                "verify_expect": payload.get("expect") if operation == "verify" else None,
                "installer_metadata": _package_metadata(payload.get("zip_url", "")) if operation == "install" else None,
                "steps": [{"id": key, "label": label, "status": "pending"} for key, label in STEPS[operation]],
                "logs": [], "created_at": datetime.now(timezone.utc).isoformat(),
            }
        for job_id in ids:
            vm_history.record(_JOBS[job_id])
        batch = {"id": batch_id, "operation": operation, "job_ids": ids, "parallelism": parallelism}
        _BATCHES[batch_id] = batch

    def run() -> None:
        if stop_on_failure:
            failed = False
            for job_id, payload in zip(ids, payloads):
                if failed:
                    with _JOBS_LOCK:
                        if _JOBS[job_id]['status']=='cancelled':
                            payload.clear()
                            continue
                        _JOBS[job_id]["status"] = "blocked"
                        _JOBS[job_id]["logs"].append("Not started: an earlier server failed. Resolve it before starting a new deployment.")
                        vm_history.record(_JOBS[job_id])
                    payload.clear()
                    continue
                _run_job(job_id, operation, payload)
                with _JOBS_LOCK:
                    failed = _JOBS[job_id]["status"] != "complete"
            return
        with ThreadPoolExecutor(max_workers=parallelism) as pool:
            list(pool.map(lambda pair: _run_job(pair[0], operation, pair[1]), zip(ids, payloads)))

    threading.Thread(target=run, daemon=True).start()
    return dict(batch)


def _new_job(operation: str, payload: dict) -> str:
    return _create_jobs(operation, [payload])["job_ids"][0]


def _set_step(job: dict, step_id: str) -> None:
    ids = [s["id"] for s in job["steps"]]
    if step_id not in ids:
        return
    index = ids.index(step_id)
    anchor=ids.index(job['resume_step']) if job.get('resume_step') in ids else 0
    for i, step in enumerate(job["steps"]):
        step["status"] = "skipped" if 0<i<anchor and i<index else "complete" if i < index else "running" if i == index else "pending"
    job["progress"] = round(index / len(ids) * 100)


def _run_job(job_id: str, operation: str, payload: dict) -> None:
    emitted = 0

    def add(line: str) -> None:
        nonlocal emitted
        if operation=='uninstall' and line.startswith('[DWRECOVERY]'):
            recovery=line[len('[DWRECOVERY]'):].strip()
            if len(recovery)<1024 and re.fullmatch(r'[A-Za-z]:\\[^\r\n]*\\DWUninstall-[a-f0-9]{32}',recovery):
                with _JOBS_LOCK:
                    _JOBS[job_id].setdefault('artifacts',{})['recovery_directory']=recovery
                    vm_history.record(_JOBS[job_id])
            return
        if line.strip() == '[DWCANCELLED]':
            with _JOBS_LOCK: _JOBS[job_id]['status'] = 'cancelled'
            return
        if line.startswith('[DWMANUAL]'):
            try:
                if len(line) > 1500000: raise ValueError('Report too large')
                report = manual_workflows.clean_report(json.loads(line[len('[DWMANUAL]'):]), payload, _redact)
                with _JOBS_LOCK: _JOBS[job_id]['manual_report'] = report
                emitted += 1
            except (ValueError, TypeError, AttributeError):
                add('[WARN] A diagnostic report could not be decoded.')
            return
        if operation in ("install", "dictionary") and line.startswith("[DWARTIFACTS]"):
            try:
                data = json.loads(line[len("[DWARTIFACTS]"):])
                allowed = {}
                for key in ("download_file", "extraction_dir", "installer_file", "secrets_file"):
                    value = data.get(key)
                    if isinstance(value, str) and len(value) <= 1024 and re.match(r"^[A-Za-z]:[\\/]", value):
                        allowed[key] = value
                if data.get("secrets_state") in ("pending", "ready", "removed", "unavailable"):
                    allowed["secrets_state"] = data["secrets_state"]
                if isinstance(data.get("staging_removed"), bool):
                    allowed["staging_removed"] = data["staging_removed"]
                with _JOBS_LOCK:
                    _JOBS[job_id].setdefault("artifacts", {}).update(allowed)
                    vm_history.record(_JOBS[job_id])
                emitted += 1
            except (ValueError, AttributeError, TypeError):
                pass
            return
        progress = re.fullmatch(r"\[DWPROGRESS:([a-z]+):(\d{1,3})(?::([^\]]{0,60}))?\]", line.strip())
        if progress:
            with _JOBS_LOCK:
                job = _JOBS.get(job_id)
                if job is not None:
                    job.setdefault("subprogress", {})[progress.group(1)] = {
                        "pct": min(100, int(progress.group(2))), "label": (progress.group(3) or "")}
            emitted += 1
            return
        marker = re.search(r"\[DWSTEP:([a-z]+)\]", line)
        version_marker = re.fullmatch(r"\[DWVERSION\](unknown|\d+(?:\.\d+){2,3}(?:[-+][A-Za-z0-9][A-Za-z0-9._-]*)?)", line.strip())
        clean = _redact(line.rstrip(), payload)
        if not clean:
            return
        emitted += 1
        with _JOBS_LOCK:
            job = _JOBS.get(job_id)
            if job:
                if version_marker:
                    detected = version_marker.group(1)
                    job["installer_metadata"] = _version_metadata(None if detected == "unknown" else detected, "installer executable")
                if marker:
                    _set_step(job, marker.group(1))
                    job['checkpoint'] = marker.group(1)
                    vm_history.record(job)
                job["logs"].append(clean[:4000])
                job["logs"] = job["logs"][-JOB_LOG_LINES:]

    script = None
    timer = None
    timer_fired = threading.Event()
    remote_sent = False
    _RUN_SLOTS.acquire()
    try:
        with _JOBS_LOCK:
            if job_id in _CANCEL_REQUESTS:
                _JOBS[job_id]['status'] = 'cancelled'
                return
            _JOBS[job_id]["status"] = "running"
            _RUN_PAYLOADS[job_id] = payload
            _set_step(_JOBS[job_id], "connect")
            vm_history.record(_JOBS[job_id])
        if operation == 'tools':
            payload['standalone_packages'], missing = utility_packages.resolve_all(payload.get('packages',[]))
            if missing: add('Standalone manifest lookup unavailable for: '+', '.join(missing)+'. WinGet remains available when installed on the VM.')
            unavailable = utility_packages.prepare_cache(payload['standalone_packages'], DATA_DIR / 'utility-cache', add)
            if unavailable: add('Controller installer cache unavailable for: '+', '.join(unavailable)+'. The VM will try the official download directly.')
        with _JOBS_LOCK:
            if job_id in _CANCEL_REQUESTS: raise InterruptedError('Terminated before VM execution.')
        proc = subprocess.Popen(
            [_powershell_path(), "-NoLogo", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", "-"],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            text=True, encoding="utf-8", errors="replace", bufsize=1,
            env=_powershell_env(),
            creationflags=subprocess.CREATE_NO_WINDOW if platform.system() == "Windows" else 0,
        )
        with _JOBS_LOCK: _RUN_PROCESSES[job_id] = proc
        timeout_seconds = (payload.get("timeout_seconds", 300) + 60) if operation in ("tools", "command") else 90 if operation == 'packagecheck' else 45 if operation == "check" else 150 if operation == "verify" else 1260 if operation == 'reboot' else 1860 if operation == 'checksengine' else 240 if operation in manual_workflows.ACTIONS else (4 * 60 * 60 + 60)

        def stop_on_timeout() -> None:
            if proc.poll() is None:
                timer_fired.set()
                with _JOBS_LOCK: timed_job=copy.deepcopy(_JOBS[job_id])
                if timed_job.get('controlled'):
                    try:
                        state=job_controls.remote_control(_sys.modules[__name__],timed_job,'terminate')
                        with _JOBS_LOCK:
                            _JOBS[job_id]['status']='cancelled' if state.get('state')=='cancelled' else 'termination_failed'
                    except Exception:
                        with _JOBS_LOCK: _JOBS[job_id]['status']='termination_failed'
                try:
                    proc.kill()
                except OSError:
                    pass

        timer = threading.Timer(timeout_seconds, stop_on_timeout)
        timer.daemon = True
        timer.start()
        script = _remote_script(payload, operation)
        assert proc.stdin is not None and proc.stdout is not None
        with _JOBS_LOCK:
            if job_id in _CANCEL_REQUESTS:
                proc.kill()
                raise InterruptedError('Terminated before VM execution.')
            remote_sent = True
            _REMOTE_STARTED.add(job_id)
        proc.stdin.write(_stdin_script(script))
        proc.stdin.close()
        for line in proc.stdout:
            add(line)
        code = proc.wait()
        timer.cancel()
        if timer_fired.is_set():
            add(f"Remote operation timed out after {timeout_seconds} seconds.")
        silent = code == 0 and not timer_fired.is_set() and emitted == 0
        if silent:
            # A "successful" run that returned nothing proves nothing about the VM.
            add("Warning: the remote runner returned no output, so the result on the VM could not be confirmed. "
                "Run Verify state, or inspect the VM directly.")
        with _JOBS_LOCK:
            job = _JOBS[job_id]
            ok = code == 0 and not timer_fired.is_set() and not (silent and (operation == "verify" or operation in manual_workflows.ACTIONS))
            if any(c.get('status') == 'fail' for c in job.get('manual_report',{}).get('checks',[]) if isinstance(c,dict)) and operation in manual_workflows.ACTIONS:
                ok = False
            if operation in manual_workflows.ACTIONS and not job.get('manual_report'):
                ok = False
                job['logs'].append('No structured workflow report was returned; the result could not be verified.')
            if job['status'] not in ('cancelled','termination_failed'): job["status"] = "complete" if ok else "failed"
            job["exit_code"] = code
    except Exception as exc:
        log.exception("DoseWatch job %s failed", job_id)
        if timer_fired.is_set():
            add(f"Remote operation timed out after {timeout_seconds} seconds.")
        add(f"Local runner error: {exc}")
        with _JOBS_LOCK:
            if _JOBS[job_id]['status'] not in ('cancelled','termination_failed'): _JOBS[job_id]["status"] = "failed"
            _JOBS[job_id]["exit_code"] = -1
    finally:
        if timer is not None:
            timer.cancel()
        # Keep results available for the UI during this app session, but never retain input payloads.
        with _JOBS_LOCK:
            _RUN_PROCESSES.pop(job_id,None)
            _RUN_PAYLOADS.pop(job_id,None)
            _REMOTE_STARTED.discard(job_id)
            if job_id in _CANCEL_REQUESTS and not remote_sent: _JOBS[job_id]['status']='cancelled'
        payload.clear()
        script = None
        with _JOBS_LOCK:
            job = _JOBS[job_id]
            job["finished_at"] = datetime.now(timezone.utc).isoformat()
            for step in job["steps"]:
                if job["status"] == "complete":
                    if step['status']!='skipped':step["status"] = "complete"
                elif step["status"] == "running":
                    step["status"] = "failed"
            if job["status"] == "complete":
                job["progress"] = 100
            vm_history.record(job)
        _RUN_SLOTS.release()


def _payload(model: TargetIn) -> dict:
    data = model.model_dump() if hasattr(model, "model_dump") else model.dict()
    _validate_common(model)
    defaults = _read_defaults()
    if not data.get("username"):
        data["username"] = defaults.get("username", "")
    if not data.get("password"):
        def account(name: object) -> str:
            name = str(name or "").strip().casefold()
            return name[2:] if name.startswith(".\\") else name
        selected = account(data.get("username", ""))
        # Preferred: "credentials": [{"username": ".\\a", "password": "..."}, ...] - one entry per account.
        saved_logins = defaults.get("credentials")
        match = next((entry for entry in saved_logins if isinstance(entry, dict) and account(entry.get("username")) == selected
                      and entry.get("password")), None) if isinstance(saved_logins, list) else None
        if match is not None:
            data["password"] = str(match["password"])
        elif isinstance(saved_logins, list) and saved_logins:
            raise HTTPException(422, "Enter the password for the selected Windows username; no saved password matches that account.")
        else:
            # Legacy single saved password.
            saved_for = account(defaults.get("password_username", defaults.get("username", "")))
            if saved_for and selected != saved_for:
                raise HTTPException(422, "Enter the password for the selected Windows username; the saved password is associated with a different account.")
            data["password"] = defaults.get("password", "")
    if not data.get("username") or not data.get("password"):
        raise HTTPException(422, "Enter VM credentials or add username/password defaults.")
    return data


def _read_defaults_file() -> dict:
    try:
        defaults = json.loads(DEFAULTS_FILE.read_text(encoding="utf-8"))
        return defaults if isinstance(defaults, dict) else {}
    except (OSError, ValueError):
        return {}


def _read_defaults() -> dict:
    return _read_defaults_file()


_DEFAULTS_LOCK = threading.Lock()


def _account_key(name: object) -> str:
    name = str(name or "").strip().casefold()
    return name[2:] if name.startswith(".\\") else name


def _saved_logins(defaults: dict) -> list[dict]:
    """Saved logins as a list; a legacy single password_username/password pair counts as one login."""
    logins = defaults.get("credentials")
    if isinstance(logins, list):
        return [dict(e) for e in logins if isinstance(e, dict) and e.get("username")]
    legacy_user = defaults.get("password_username") or defaults.get("username")
    if legacy_user and defaults.get("password"):
        return [{"username": str(legacy_user), "password": str(defaults["password"])}]
    return []


def _write_defaults_file(defaults: dict) -> None:
    text = json.dumps(defaults, indent=2, ensure_ascii=False) + "\n"
    temporary = DEFAULTS_FILE.with_name(DEFAULTS_FILE.name + ".tmp")
    temporary.write_text(text, encoding="utf-8")
    # On Windows a rename onto the target can fail transiently while antivirus or OneDrive holds the file.
    for attempt in range(6):
        try:
            temporary.replace(DEFAULTS_FILE)
            return
        except PermissionError:
            time.sleep(0.1 * (attempt + 1))
    DEFAULTS_FILE.write_text(text, encoding="utf-8")  # last resort: in-place write
    try:
        temporary.unlink()
    except OSError:
        pass


class SavedLoginIn(BaseModel):
    username: str = Field(min_length=1, max_length=255)
    password: str = Field(default="", max_length=512)


def _validate_saved_login(login: SavedLoginIn, need_password: bool) -> None:
    if not login.username.strip() or any(ch in login.username for ch in ("\r", "\n", "\x00")):
        raise HTTPException(422, "Enter a Windows username without line breaks.")
    if need_password and not login.password:
        raise HTTPException(422, "Enter a password to save.")
    if any(ch in login.password for ch in ("\r", "\n", "\x00")):
        raise HTTPException(422, "Password contains an unsupported control character.")


def _install_payload(request: InstallIn) -> dict:
    data = _payload(request)
    data.update({key:getattr(request,key) for key in ("installation_mode","upgrade_target_version","upgrade_from_version","upgrade_backup_reference")})
    defaults = _read_defaults()
    for key in ("zip_url", "system_id", "serial_number", "license_key", "serphy_password", "admin_password", "new_root_password"):
        if not data.get(key):
            data[key] = defaults.get(key, "")
    if data.get("current_root_has_no_password", False):
        data["current_root_password"] = ""
    elif not data.get("current_root_password"):
        data["current_root_password"] = defaults.get("current_root_password", "")
    data["use_generated_root_password"] = not data.get("current_root_password") and not data.get("current_root_has_no_password")
    return data


@app.get("/", include_in_schema=False)
def home() -> FileResponse:
    return FileResponse(STATIC / "index.html", headers={"Cache-Control": "no-store"})


@app.get("/api/credentials")
def list_saved_logins() -> dict:
    # Passwords are never returned.
    return {"logins": [{"username": e["username"], "has_password": bool(e.get("password"))}
                       for e in _saved_logins(_read_defaults_file())]}


@app.post("/api/credentials")
def save_login(request: SavedLoginIn) -> dict:
    _validate_saved_login(request, need_password=True)
    with _DEFAULTS_LOCK:
        defaults = _read_defaults_file()
        logins = _saved_logins(defaults)  # also migrates a legacy single pair on first save
        entry = {"username": request.username.strip(), "password": request.password}
        for index, existing in enumerate(logins):
            if _account_key(existing["username"]) == _account_key(entry["username"]):
                logins[index] = entry
                break
        else:
            logins.append(entry)
        defaults["credentials"] = logins
        try:
            _write_defaults_file(defaults)
        except OSError as exc:
            log.error("Could not write defaults file: %s", exc.__class__.__name__)
            raise HTTPException(500, "Could not save the login to defaults.json.") from exc
    return {"saved": entry["username"]}


@app.post("/api/credentials/delete")
def delete_login(request: SavedLoginIn) -> dict:
    _validate_saved_login(request, need_password=False)
    with _DEFAULTS_LOCK:
        defaults = _read_defaults_file()
        logins = _saved_logins(defaults)
        kept = [e for e in logins if _account_key(e["username"]) != _account_key(request.username)]
        if len(kept) == len(logins):
            raise HTTPException(404, "No saved login matches that username.")
        defaults["credentials"] = kept
        try:
            _write_defaults_file(defaults)
        except OSError as exc:
            log.error("Could not write defaults file: %s", exc.__class__.__name__)
            raise HTTPException(500, "Could not update defaults.json.") from exc
    return {"removed": request.username}


@app.get("/api/health")
def health() -> dict:
    return {"status": "ok", "remote_method": "PowerShell Remoting (WinRM)", "uninstall_workflow": "configured-script"}


@app.get('/api/defaults')
def public_defaults() -> JSONResponse:
    defaults = _read_defaults()
    models = (InstallIn, UninstallIn, VerifyIn, ToolsIn, CommandIn, DatabaseAccessIn, manual_workflows.ManualRun)
    sections = {model.defaults_section: operation_defaults.public_section(model) for model in models}
    ui = defaults.get('ui', {})
    sections['ui'] = {key: ui.get(key, False) for key in ('prerequisites', 'manual_checklist_open', 'post_checks_open') if isinstance(ui, dict) and isinstance(ui.get(key, False), bool)}
    secrets = {key: bool(value) for key, value in operation_defaults.configured('install', InstallIn.model_fields, defaults).items() if key in operation_defaults.PRIVATE}
    secrets['db_password'] = bool(operation_defaults.database_password(sections['database']['user'], defaults=defaults))
    secrets['password'] = bool(defaults.get('password') or any(entry.get('password') for entry in _saved_logins(defaults)))
    return JSONResponse({'sections': sections, 'windows': {'username': str(defaults.get('username', ''))}, 'secrets': secrets, 'read_only_preview': PREVIEW_READ_ONLY}, headers={'Cache-Control': 'no-store'})


@app.post("/api/rdp/connect")
def connect_rdp(request: TargetIn) -> dict:
    _validate_common(request)
    payload = _payload(request)
    if platform.system() != "Windows":
        raise HTTPException(400, "RDP launch requires DevHub to run on Windows.")
    username = payload["username"]
    if username.startswith((".\\", "./")):
        username = f"{request.host}\\{username[2:]}"
    result = subprocess.run(
        ["cmdkey", f"/generic:TERMSRV/{request.host}", f"/user:{username}", f"/pass:{payload['password']}"],
        capture_output=True, text=True, timeout=10,
    )
    if result.returncode:
        raise HTTPException(500, (result.stderr or result.stdout or "Could not stage RDP credential.").strip())
    try:
        proc = subprocess.Popen(["mstsc", f"/v:{request.host}"])
    except OSError as exc:
        subprocess.run(["cmdkey", f"/delete:TERMSRV/{request.host}"], capture_output=True)
        raise HTTPException(500, f"Could not launch RDP: {exc}") from exc
    threading.Thread(
        target=lambda: (proc.wait(), subprocess.run(["cmdkey", f"/delete:TERMSRV/{request.host}"], capture_output=True)),
        daemon=True,
    ).start()
    return {"status": "launched", "host": request.host}


@app.post("/api/preflight")
def preflight(request: TargetIn) -> dict:
    _validate_common(request)
    payload = _payload(request)
    job_id = _new_job("check", payload)
    return {"job_id": job_id}


def _validate_install(request: InstallIn) -> dict:
    post_only=request.resume_from in ('database','secrets','cleanup')
    if request.installation_mode == 'upgrade':
        if not request.upgrade_target_version:
            detected = _package_metadata(request.zip_url).get('version')
            if detected and not re.match(r'20\d{2}\.', detected):
                request = request.model_copy(update={'upgrade_target_version': detected})
        if not re.fullmatch(r'\d+\.\d+\.\d+(?:\.\d+)?', request.upgrade_target_version):
            raise HTTPException(422, 'Enter the target DW product version for the upgrade.')
        if request.upgrade_from_version and not re.fullmatch(r'\d+\.\d+\.\d+(?:\.\d+)?', request.upgrade_from_version):
            raise HTTPException(422, 'The reviewed installed version is invalid.')
        if not request.upgrade_backup_reference.strip():
            raise HTTPException(422, 'Record the existing database/configuration backup or VM snapshot reference before upgrading (manual section 5.2).')
        if not post_only and not re.fullmatch(r'[a-fA-F0-9]{32}', request.package_md5):
            raise HTTPException(422, 'Supply the new installer package MD5 for an upgrade.')
        if request.varfile_overrides.strip():
            raise HTTPException(422, 'Clear fresh-install response overrides. Review existing settings in the vendor upgrade wizard.')
        request = request.model_copy(update={'unattended':False,'replace_drives':False,'map_package_drives_to_c':False,
            'apply_root_grant':False,'cleanup_staging':False,
            'install_chrome':False,'install_heidisql':False,'install_notepadpp':False,'preserve_generated_secrets':True})

    _validate_common(request)
    _validate_windows_folder(request.staging_dir, "Temporary package folder")
    _validate_windows_folder(request.install_root, "Install root")
    if not re.fullmatch(r"[A-Za-z]:[\\/]SerphyDose", request.install_root, re.IGNORECASE):
        raise HTTPException(422, "Install root must be a top-level SerphyDose folder, for example D:\\SerphyDose.")
    for path, label in ((request.data_dir, "Database directory"), (request.jms_dir, "JMS directory"), (request.esb_dir, "ESB directory")):
        _validate_windows_folder(path, label)
    if request.package_md5 and not re.fullmatch(r"[a-fA-F0-9]{32}", request.package_md5):
        raise HTTPException(422, "Package MD5 must contain exactly 32 hexadecimal characters.")
    staging = ntpath.normcase(ntpath.normpath(request.staging_dir.replace("/", "\\")))
    install_root = ntpath.normcase(ntpath.normpath(request.install_root.replace("/", "\\")))
    try:
        staging_inside_install = ntpath.commonpath([staging, install_root]) == install_root
    except ValueError:
        staging_inside_install = False
    if staging_inside_install:
        raise HTTPException(422, "Temporary package folder cannot be inside the DoseWatch install root.")
    if request.secrets_path:
        secret_path = request.secrets_path.replace("/", "\\")
        parent = ntpath.dirname(secret_path)
        _validate_windows_folder(parent, "secrets.json parent folder")
        if ntpath.basename(secret_path).lower() != "secrets.json" or any(ch in secret_path for ch in ("\r", "\n", "\x00")):
            raise HTTPException(422, "Secrets path must end with secrets.json.")
    payload = _install_payload(request)
    if post_only: payload['zip_url']=request.zip_url.strip()
    for key in ("data_dir", "jms_dir", "esb_dir"):
        payload[key] = payload[key].replace("\\", "/")
    managed_keys = {"general.systemid", "general.installlocation", "general.serialno", "db.datadirlocation", "db.myinilocation",
                    "microservice.deadletterdirectory", "microservice.esbdeadletterdirectory", "db.install", "dosewatch.install",
                    "serphylink.install", "gemedia.install", "rabbitmq.install", "objectiveiq.install", "dosewatch.slaveserver",
                    "serphylink.slaveserver", "db.serverip", "db.serverport", "dw.master.server.ip", "objectiveiq.gemedia.server.ip"}
    for line in payload["varfile_overrides"].splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        if "=" not in line or not line.split("=", 1)[0].strip():
            raise HTTPException(422, "Response-file overrides must use key=value, one per line.")
        if line.split("=", 1)[0].strip().casefold() in managed_keys:
            raise HTTPException(422, "Use the dedicated fields for topology, identity, and managed path settings.")
    if (payload['zip_url'] or not post_only) and not re.fullmatch(r"https?://\S+", payload["zip_url"], re.IGNORECASE):
        raise HTTPException(422, "Installer ZIP URL must use HTTP or HTTPS.")
    if request.installation_mode != "upgrade" and not post_only and not payload.get("system_id"):
        raise HTTPException(422, "System ID is required and no local default is configured.")
    if request.installation_mode != "upgrade" and not post_only and not payload.get("license_key"):
        raise HTTPException(422, "License is required and no local default is configured.")
    if not request.preserve_generated_secrets and not payload.get("serphy_password"):
        raise HTTPException(422, "Serphy password is required and no local default is configured.")
    if payload['system_id'] and not re.fullmatch(r"[A-Za-z0-9._-]+", payload["system_id"]):
        raise HTTPException(422, "System ID may contain letters, digits, dot, underscore, and hyphen.")
    if payload["serial_number"] and not re.fullmatch(r"[A-Za-z0-9._-]+", payload["serial_number"]):
        raise HTTPException(422, "Serial number may contain letters, digits, dot, underscore, and hyphen.")
    for label, secret in (("License", payload["license_key"]), ("Serphy password", payload["serphy_password"]),
                          ("Admin password", payload["admin_password"]),
                          ("Current database password", payload["current_root_password"]),
                          ("New database password", payload["new_root_password"])):
        if any(ch in secret for ch in ("\r", "\n", "\x00")):
            raise HTTPException(422, f"{label} contains an unsupported control character.")
    if request.apply_root_grant and request.resume_from not in ('secrets','cleanup') and not payload["new_root_password"]:
        raise HTTPException(422, "Enter the new root@% password or turn off the root grant option.")
    if request.apply_root_grant and not re.fullmatch(r"[A-Za-z0-9.-]+", request.mysql_host):
        raise HTTPException(422, "MySQL host must be a hostname or IP without a port.")
    return payload


def _validate_verify(request: VerifyIn) -> dict:
    _validate_common(request)
    _validate_windows_folder(request.install_root, "Install root")
    if not re.fullmatch(r"[A-Za-z]:[\\/]SerphyDose", request.install_root, re.IGNORECASE):
        raise HTTPException(422, "Install root must be a top-level SerphyDose folder, for example D:\\SerphyDose.")
    if len(request.check_paths) > 20:
        raise HTTPException(422, "Enter no more than 20 folders to check.")
    for path in request.check_paths:
        _validate_windows_folder(path, "Folder to check")
    return _payload(request)


def _validate_uninstall(request: UninstallIn) -> dict:
    _validate_common(request)
    _validate_windows_folder(request.install_root, "Install root")
    if not re.fullmatch(r"[A-Za-z]:[\\/]SerphyDose", request.install_root, re.IGNORECASE):
        raise HTTPException(422, "Removal must target a top-level SerphyDose folder, for example D:\\SerphyDose.")
    if request.confirmation != "UNINSTALL":
        raise HTTPException(422, "Type UNINSTALL in the confirmation field to continue.")
    if request.remove_legacy_components and not request.remove_database_components:
        raise HTTPException(422, "Legacy MSI removal also requires selecting database component removal.")
    if request.external_data_paths and request.data_disposition != "Delete":
        raise HTTPException(422, "Extra folder deletion requires Delete mode.")
    if request.data_disposition != 'Delete' and not request.data_paths:
        raise HTTPException(422, "Enter at least one data path inside the install root.")
    if len(request.data_paths) > 20:
        raise HTTPException(422, "Enter no more than 20 data paths.")
    root = ntpath.normcase(ntpath.normpath(request.install_root.replace("/", "\\")))
    for path in request.external_data_paths:
        _validate_windows_folder(path, "Extra cleanup folder")
        normalized = ntpath.normcase(ntpath.normpath(path.replace("/", "\\")))
        tail = ntpath.splitdrive(normalized)[1].strip("\\").casefold()
        if tail in {"windows", "program files", "program files (x86)", "programdata", "users", "documents and settings", "$recycle.bin", "system volume information"} or tail.startswith("windows\\"):
            raise HTTPException(422, "System directories cannot be used as cleanup folders.")
        if normalized == root or normalized.startswith(root + "\\") or root.startswith(normalized + "\\"):
            raise HTTPException(422, "Extra cleanup folders must be separate from the install root.")
    normalized_paths = []
    for path in request.data_paths:
        normalized = ntpath.normcase(ntpath.normpath(path.replace("/", "\\")))
        if not normalized.startswith(root + "\\") or any(ch in path for ch in ("\r", "\n", "\x00")):
            raise HTTPException(422, "Every data path must be a valid path inside the install root.")
        normalized_paths.append(normalized)
        if normalized == root + "\\.install4j" or normalized.startswith(root + "\\.install4j\\"):
            raise HTTPException(422, "Installer metadata cannot be moved before vendor removal.")
    for path in normalized_paths:
        if any(other != path and other.startswith(path + "\\") for other in normalized_paths):
            raise HTTPException(422, "Data paths cannot be nested inside each other.")
    if request.uninstaller_path and not ntpath.normcase(ntpath.normpath(request.uninstaller_path.replace("/", "\\"))).startswith(root + "\\"):
        raise HTTPException(422, "Vendor uninstaller path must be inside the install root.")
    return _payload(request)


@app.post("/api/install")
def install(request: InstallIn) -> dict:
    return {"job_id": _new_job("install", _validate_install(request))}


@app.post("/api/uninstall")
def uninstall(request: UninstallIn) -> dict:
    return {"job_id": _new_job("uninstall", _validate_uninstall(request))}


@app.post("/api/batches")
def create_batch(request: BatchIn) -> dict:
    targets = list(request.targets)
    distributed = request.topology == "distributed"
    if distributed:
        roles = [t.role for t in targets]
        if "single" in roles or len(roles) != len(set(roles)) or not {"database", "core-master", "link-master"}.issubset(roles):
            raise HTTPException(422, "Distributed setup requires one database, one master core and one master DataLink; optionally add one slave of each.")
        for target in targets:
            try:
                ipaddress.IPv4Address(target.host)
            except ValueError:
                raise HTTPException(422, "Use each server's actual IPv4 address for a distributed setup.")
        order = ["database", "core-master", "core-slave", "link-master", "link-slave"]
        targets.sort(key=lambda t: order.index(t.role), reverse=request.operation == "uninstall")
    elif any(t.role != "single" for t in targets):
        raise HTTPException(422, "Choose distributed topology to deploy separate database, core and DataLink roles.")
    payloads = []
    for target in targets:
        values = target.model_dump()
        if request.operation in ("tools", "command"):
            options = request.tools if request.operation == "tools" else request.command
            if options is None:
                raise HTTPException(422, "Supply settings for the selected VM action.")
            if request.operation == "command":
                if not options.command.strip() or "\x00" in options.command:
                    raise HTTPException(422, "Enter a non-empty command without NUL characters.")
                folder = options.working_directory
                if not re.fullmatch(r"[A-Za-z]:[\\/](?:[^<>:\"|?*\x00-\x1f]*)", folder):
                    raise HTTPException(422, "Working directory must be an absolute local Windows path.")
                if any(not v or len(v) > 512 for v in options.redact_values):
                    raise HTTPException(422, "Redaction values must be non-empty and at most 512 characters.")
            payload = _payload(TargetIn(**values))
            payload.update(options.model_dump())
            if request.operation == "tools":
                payload["packages"] = list(dict.fromkeys(payload["packages"]))
            payload["role"] = target.role
            payloads.append(payload)
            continue
        if request.operation == "check":
            payload = _payload(TargetIn(**values))
            payload["role"] = target.role
            payloads.append(payload)
            continue
        if request.operation == "verify":
            data = (request.verify or VerifyIn(host="options")).model_dump()
            for key in ("host", "username", "password"):
                data[key] = values[key]
            payload = _validate_verify(VerifyIn(**data))
            payload["role"] = target.role
            payloads.append(payload)
            continue
        options = request.install if request.operation == "install" else request.uninstall
        if options is None:
            raise HTTPException(422, "Supply options for the selected operation.")
        data = options.model_dump()
        for key in ("host", "username", "password"):
            data[key] = values[key]
        if request.operation == "install":
            if values["system_id"]:
                data["system_id"] = values["system_id"]
            data["varfile_overrides"] = "\n".join(filter(None, [data["varfile_overrides"], values["varfile_overrides"]]))
            payload = _validate_install(InstallIn(**data))
            payload["role"] = target.role
            if distributed:
                db_host = next(t.host for t in targets if t.role == "database")
                master_host = next(t.host for t in targets if t.role == "core-master")
            else:
                db_host = master_host = "127.0.0.1"
            role = target.role
            flags = {
                "DB.install": role in ("single", "database"),
                "dosewatch.install": role in ("single", "core-master", "core-slave"),
                "serphylink.install": role in ("single", "link-master", "link-slave"),
                "gemedia.install": role in ("single", "database"),
                "rabbitmq.install": role in ("single", "core-master"),
                "objectiveiq.install": role in ("single", "core-master"),
                "dosewatch.slaveServer": role == "core-slave",
                "serphylink.slaveServer": role == "link-slave",
            }
            payload["managed_varfile"] = {k: str(v).lower() for k, v in flags.items()}
            payload["managed_varfile"].update({"db.serverIp": db_host, "db.serverPort": str(data["mysql_port"]),
                "dw.master.server.ip": master_host, "objectiveiq.gemedia.server.ip": db_host if distributed else "localhost"})
            if role not in ("single", "database"):
                payload["apply_root_grant"] = False
            payloads.append(payload)
        else:
            payload = _validate_uninstall(UninstallIn(**data))
            payload["role"] = target.role
            if distributed and target.role != "database":
                # Shared database components are only removed on the database VM.
                payload["remove_database_components"] = False
                payload["remove_legacy_components"] = False
                payload["external_data_paths"] = []
            payloads.append(payload)
    # Validate every target before reserving hosts or executing any commands.
    return _create_jobs(request.operation, payloads, 1 if distributed else request.parallelism,
                        stop_on_failure=distributed and request.operation in ("install", "uninstall"))


_VM_RUNNABLE_FIXES = {"service-stop-hang", "domain-account"}
_SERVICE_WAIT = re.compile(r"Waiting for service '([^']+)' to stop")
_TRUSTED_HOSTS_CMD = ("New-ItemProperty 'HKLM:\\SOFTWARE\\Microsoft\\Windows\\CurrentVersion\\WSMAN\\Client' "
                      "-Name TrustedHosts -Value '{host}' -PropertyType String -Force; Restart-Service WinRM -Force")


def diagnose_job(job: dict) -> list[dict]:
    """Known failure signatures -> cause and copyable fix steps. Read-only; derived from the job's own log."""
    logs = [str(line) for line in (job.get("logs") or [])]
    # On failure PowerShell echoes the runner's own source ("try {" ... "} : <message>") into the log; its comments
    # mention error codes and must not be mistaken for the real error, so keep only the text after "} : ".
    cleaned: list[str] = []
    in_echo = False
    for line in logs:
        if not in_echo and line.rstrip() == "try {":
            in_echo = True
            continue
        if in_echo:
            if line.startswith("} : "):
                in_echo = False
                cleaned.append(line[4:])
            continue
        cleaned.append(line)
    text = "\n".join(cleaned)
    host = str(job.get("host") or "<vm-ip>")
    status = job.get("status")
    fixes: list[dict] = []

    def add(fix_id: str, title: str, cause: str, steps: list[dict]) -> None:
        for step in steps:  # steps for this PC can be applied from the tool (Windows asks for admin approval)
            if step["where"].startswith("This PC") and step["command"]:
                step["run"] = "pc"
            elif step["where"].startswith("VM") and step["command"] and fix_id in _VM_RUNNABLE_FIXES:
                step["run"] = "vm"  # runs over the working WinRM connection with the saved login
            else:
                step["run"] = ""
        fixes.append({"id": fix_id, "title": title, "cause": cause, "steps": steps})

    if status == "running":
        waits = _SERVICE_WAIT.findall(text)
        if len(waits) >= 30:
            service = waits[-1]
            inner = re.search(r"\(([A-Za-z0-9_. -]+)\)\s*$", service)
            name = (inner.group(1) if inner else service)
            name = re.sub(r"[^A-Za-z0-9_. -]", "", name)  # value is pasted into a command: keep it inert
            add("service-stop-hang", f"Service '{service}' is not stopping",
                "The uninstall is waiting for a Windows service that is not responding to a stop request.",
                [{"where": "VM (elevated PowerShell)", "note": "End the service's process. The uninstall then continues on its own.",
                  "command": f"$s = Get-CimInstance Win32_Service -Filter \"Name='{name}'\"; $s | Select Name,State,ProcessId; if ($s.ProcessId) {{ Stop-Process -Id $s.ProcessId -Force }}"}])
        return fixes
    if status not in ("failed", "blocked"):
        return fixes

    if re.search(r"0x8009030e|TrustedHosts", text):
        add("trusted-hosts", "This PC does not trust the VM address",
            "WinRM over HTTP by IP needs the VM address in this PC's TrustedHosts list. The tool already retries over HTTPS (5986); if that failed too, see the login fix.",
            [{"where": "This PC (elevated PowerShell)", "note": "Use this registry value. Do NOT create the HKLM:\\SOFTWARE\\Policies\\...\\WinRM\\Client key: it stopped the WinRM service here (error 1359).",
              "command": _TRUSTED_HOSTS_CMD.format(host=host)}])
    if re.search(r"Access is denied", text):
        add("domain-account", "Access is denied: use the VM's machine name in the username",
            "If the VM is domain-joined, 'Administrator' or '.\\Administrator' is looked up in the domain, which rejects the local password.",
            [{"where": "VM (PowerShell)", "note": "Read the VM computer name and domain state.",
              "command": "Get-CimInstance Win32_ComputerSystem | Select Name,PartOfDomain,Domain"},
             {"where": "Tool", "note": "Open Saved logins and save the account as <ComputerName>\\Administrator (for example INBLWYSTO132024\\Administrator), then select that username. If it still fails, the password itself is wrong.",
              "command": ""}])
    if re.search(r"An internal error occurred|0x8007054F|WSManFault", text):
        add("local-winrm", "WinRM on this PC is not working",
            "Test-WSMan fails even for localhost, so the local WinRM client/service is stopped or broken.",
            [{"where": "This PC (elevated PowerShell)", "note": "Restart the service and test.",
              "command": "Restart-Service WinRM -Force; Get-Service WinRM | Format-List Name,Status; Test-WSMan localhost"},
             {"where": "This PC (elevated PowerShell)", "note": "If it will not start, remove any TrustedHosts policy key and use the registry value instead.",
              "command": "Remove-Item 'HKLM:\\SOFTWARE\\Policies\\Microsoft\\Windows\\WinRM\\Client' -ErrorAction SilentlyContinue; Start-Service WinRM"}])
    if re.search(r"cannot connect to the destination|WinRM cannot complete|timed out|The WS-Management service cannot", text, re.I) \
            and not any(f["id"] == "local-winrm" for f in fixes):
        add("vm-winrm", "The VM's WinRM is not answering",
            "The listener is missing or the WinRM service is stopped on the VM.",
            [{"where": "VM (elevated PowerShell, over RDP)", "note": "Restart WinRM and confirm the listeners.",
              "command": "Restart-Service WinRM; winrm enumerate winrm/config/listener; Test-WSMan localhost"},
             {"where": "VM (elevated PowerShell)", "note": "Only if the listener list is empty.",
              "command": "winrm quickconfig -q"}])
    if re.search(r"trust relationship|SSL/TLS secure channel|remote certificate is invalid", text, re.I):
        add("package-tls", "The VM does not trust the package server's certificate",
            "The VM could not verify the TLS certificate of the package server (usually a corporate root CA missing on the VM).",
            [{"where": "VM (elevated PowerShell, preferred)", "note": "Import the company root CA on the VM, then retry. Export the CA from this PC first (certmgr.msc > Trusted Root), copy it to the VM, then:",
              "command": "Import-Certificate -FilePath C:\\corp-root-ca.cer -CertStoreLocation Cert:\\LocalMachine\\Root"},
             {"where": "Tool", "note": "Or, for this run only: Configure > Advanced options > tick 'Allow untrusted certificate for the package download'. It weakens a security check and no MD5 is set, so use it only on a trusted network.",
              "command": ""}])
    if re.search(r"\(40[13]\)|Unauthorized|Forbidden", text) and "package-tls" not in [f["id"] for f in fixes]:
        add("package-auth", "The package server refused the download (401/403)",
            "Jenkins requires a login for this artifact, and the VM downloads anonymously.",
            [{"where": "Tool", "note": "Use a package URL that works without a login, or ask the Jenkins owner for an artifact link reachable from the VM.", "command": ""}])
    if re.search(r"not running as an elevated administrator", text):
        add("not-admin", "The remote account is not elevated",
            "The account can sign in but its WinRM session has no administrator rights (not in Administrators, or UAC remote token filtering).",
            [{"where": "VM (elevated PowerShell, over RDP)", "note": "Add the account to Administrators, or use the built-in Administrator (named <ComputerName>\\Administrator).",
              "command": "Add-LocalGroupMember -Group 'Administrators' -Member '<account>'"},
             {"where": "VM (elevated PowerShell, over RDP)", "note": "For a non-built-in local admin, allow remote administrative tokens, then sign in again.",
              "command": "New-ItemProperty 'HKLM:\\SOFTWARE\\Microsoft\\Windows\\CurrentVersion\\Policies\\System' -Name LocalAccountTokenFilterPolicy -Value 1 -PropertyType DWord -Force"}])
    if re.search(r"No active session for", text):
        add("no-rdp-session", "No active RDP session for the installer account",
            "The installer wizard is an interactive scheduled task and only appears in that account's active session.",
            [{"where": "This PC", "note": "Open an RDP connection to the VM as the same account (use the Open RDP link on the server row), keep it connected, then run the install again.", "command": ""}])
    if re.search(r"returned no output", text):
        add("no-output", "The remote runner returned no output",
            "PowerShell read the script from stdin and ran nothing. This tool pads the script to prevent it; if you see this, the server code is out of date.",
            [{"where": "This PC", "note": "Restart the tool server so it loads the current code, then retry.", "command": ""}])
    return fixes


class ApplyFixIn(BaseModel):
    job_id: str = Field(min_length=1, max_length=64)
    fix_id: str = Field(min_length=1, max_length=64)
    step: int = Field(ge=0, le=20)
    username: str = Field(default="", max_length=255)


@app.post("/api/fixes/apply")
def apply_fix(request: ApplyFixIn) -> dict:
    """Run a fix step for THIS PC. The command is regenerated server-side from the job's own log; the browser
    never supplies command text. Windows shows its own admin-approval prompt for the elevated PowerShell."""
    with _JOBS_LOCK:
        job = copy.deepcopy(_JOBS.get(request.job_id))
    if not job:
        raise HTTPException(404, "Job not found; the app may have restarted.")
    fix = next((f for f in diagnose_job(job) if f["id"] == request.fix_id), None)
    run_kind = fix["steps"][request.step].get("run") if fix and request.step < len(fix["steps"]) else None
    if run_kind not in ("pc", "vm"):
        raise HTTPException(422, "That fix step cannot be applied from the tool.")
    if run_kind == "vm":
        # Same generic VM command operation the tool already has; the command text is the server's, never the browser's.
        username = request.username.strip() or _read_defaults().get("username", "")
        batch = create_batch(BatchIn(operation="command", targets=[BatchTarget(host=job["host"], username=username, password="")],
                                     command=CommandIn(command=fix["steps"][request.step]["command"], shell="powershell", timeout_seconds=120)))
        return {"ok": True, "batch_id": batch["id"], "message": "Running on the VM…"}
    if platform.system() != "Windows":
        raise HTTPException(422, "Applying PC fixes is only supported on Windows.")
    command = fix["steps"][request.step]["command"]
    encoded = base64.b64encode(command.encode("utf-16-le")).decode("ascii")
    launcher = ("try { $p = Start-Process powershell -Verb RunAs -Wait -PassThru -WindowStyle Hidden "
                f"-ArgumentList '-NoProfile','-NonInteractive','-EncodedCommand','{encoded}'; exit $p.ExitCode }} "
                "catch { Write-Output ('Not applied: ' + $_.Exception.Message); exit 2 }")
    try:
        result = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", launcher],
                                capture_output=True, text=True, timeout=300, env=_powershell_env(),
                                creationflags=subprocess.CREATE_NO_WINDOW)
    except subprocess.TimeoutExpired:
        return {"ok": False, "message": "Timed out waiting for the admin approval or the command."}
    output = (result.stdout or "").strip()
    if result.returncode == 0:
        return {"ok": True, "message": "Applied. Retry the operation."}
    return {"ok": False, "message": output or f"The elevated command exited with code {result.returncode}."}


_CLEANUP_COMMAND = r"""$ErrorActionPreference = 'Continue'
$stage = '__STAGE__'.TrimEnd('\')
$prefix = $stage + '\'
$removed = 0
foreach ($t in @(Get-ScheduledTask -ErrorAction SilentlyContinue | Where-Object { $_.TaskName -like 'DWInstall-*' })) {
    Stop-ScheduledTask -TaskName $t.TaskName -ErrorAction SilentlyContinue
    Unregister-ScheduledTask -TaskName $t.TaskName -Confirm:$false -ErrorAction SilentlyContinue
    Write-Output "Removed installer task $($t.TaskName)."; $removed++
}
# Match by executable path only (never by command line) so this runner cannot end itself or its parent.
foreach ($p in @(Get-CimInstance Win32_Process -ErrorAction SilentlyContinue | Where-Object { $_.ProcessId -ne $PID -and $_.ExecutablePath -and $_.ExecutablePath.StartsWith($prefix, [StringComparison]::OrdinalIgnoreCase) })) {
    Write-Output "Ended installer process $($p.Name) (PID $($p.ProcessId))."; Stop-Process -Id $p.ProcessId -Force -ErrorAction SilentlyContinue; $removed++
}
Start-Sleep -Seconds 2
if (Test-Path -LiteralPath $stage) {
    foreach ($d in @(Get-ChildItem -LiteralPath $stage -Directory -Force -ErrorAction SilentlyContinue | Where-Object { $_.Name -match '^DoseWatch-[0-9a-f]{32}$' })) {
        if ($d.Attributes -band [IO.FileAttributes]::ReparsePoint) { Write-Output "Skipped (junction): $($d.FullName)"; continue }
        try { Remove-Item -LiteralPath $d.FullName -Recurse -Force -ErrorAction Stop } catch { & cmd.exe /c ('rd /s /q "\\?\' + $d.FullName + '"') 2>&1 | Out-Null }
        if (Test-Path -LiteralPath $d.FullName) { Write-Output "Could not fully remove: $($d.FullName)" } else { Write-Output "Removed old package folder $($d.FullName)."; $removed++ }
    }
}
if (-not $removed) { Write-Output 'Nothing to clean up.' } else { Write-Output "Cleaned up $removed item(s)." }
"""


class CleanupIn(BaseModel):
    host: str = Field(min_length=1, max_length=253)
    username: str = Field(default="", max_length=255)
    staging_dir: str = Field(default=r"C:\DWInstall", min_length=3, max_length=260)


@app.post("/api/vm/cleanup")
def vm_cleanup(request: CleanupIn) -> dict:
    """Stop leftover installer tasks/processes and delete old package folders on one idle VM, via the command operation."""
    _validate_common(TargetIn(host=request.host, username=request.username))
    _validate_windows_folder(request.staging_dir, "Staging folder")
    tail = ntpath.normcase(ntpath.normpath(request.staging_dir.replace("/", "\\")))[3:]
    if tail in {"windows", "program files", "program files (x86)", "programdata", "users", "documents and settings", "$recycle.bin", "system volume information"} or tail.startswith("windows\\"):
        raise HTTPException(422, "System directories cannot be used as the staging folder.")
    command = _CLEANUP_COMMAND.replace("__STAGE__", request.staging_dir.strip().replace("'", "''"))
    batch = create_batch(BatchIn(operation="command", targets=[BatchTarget(host=request.host, username=request.username, password="")],
                                 command=CommandIn(command=command, shell="powershell", timeout_seconds=300)))
    return {"batch_id": batch["id"]}



_PACKAGES_COMMAND = r"""$ErrorActionPreference = 'Continue'
$stage = '__STAGE__'.TrimEnd('\')
if (Test-Path -LiteralPath $stage) {
    foreach ($d in @(Get-ChildItem -LiteralPath $stage -Directory -Force -ErrorAction SilentlyContinue | Where-Object { $_.Name -match '^DoseWatch-[0-9a-f]{32}$' } | Sort-Object LastWriteTime -Descending)) {
        if ($d.Attributes -band [IO.FileAttributes]::ReparsePoint) { continue }
        $marker = Join-Path $d.FullName 'package-info.json'
        if (-not (Test-Path -LiteralPath $marker) -or -not (Test-Path -LiteralPath (Join-Path $d.FullName 'package'))) { continue }
        try { $info = Get-Content -LiteralPath $marker -Raw | ConvertFrom-Json } catch { continue }
        $zip=Join-Path $d.FullName 'dosewatch-installer.zip'
        if ($info.complete -and (Test-Path -LiteralPath $zip -PathType Leaf) -and (Get-Item -LiteralPath $zip).Length -eq [int64]$info.zip_bytes) { 'PKG|' + $d.Name + '|' + $info.url_hash + '|' + $info.zip_bytes + '|' + $info.created }
    }
}
'DONE'
"""
_PACKAGE_QUERIES: dict[str, str] = {}


def _url_hash(url: str) -> str:
    """Same fingerprint the install script writes into package-info.json (SHA-256 of the URL text, first 16 hex, upper case)."""
    return hashlib.sha256(url.encode("utf-8")).hexdigest()[:16].upper()


class PackagesIn(TargetIn):
    defaults_section = 'install'
    zip_url: str = Field(default="", max_length=2048)
    staging_dir: str = Field(default=r"C:\DWInstall", min_length=3, max_length=260)


@app.post("/api/vm/packages")
def vm_packages(request: PackagesIn) -> dict:
    """List complete packages already on the VM (read-only) so the UI can ask: reuse one, or do a clean fresh install."""
    _validate_common(request)
    _validate_windows_folder(request.staging_dir, "Staging folder")
    payload=_payload(TargetIn(host=request.host,username=request.username,password=request.password))
    payload['staging_dir']=request.staging_dir
    payload['read_only']=True
    batch = _create_jobs('packagecheck',[payload])
    _PACKAGE_QUERIES[batch["id"]] = _url_hash(request.zip_url.strip() or str(_read_defaults().get('zip_url','')))
    return {"batch_id": batch["id"]}


@app.get("/api/vm/packages/{batch_id}")
def vm_packages_result(batch_id: str) -> dict:
    with _JOBS_LOCK:
        batch = _BATCHES.get(batch_id)
        job = copy.deepcopy(_JOBS.get(batch["job_ids"][0])) if batch else None
    if not job or batch_id not in _PACKAGE_QUERIES:
        raise HTTPException(404, "Package lookup not found.")
    if job["status"] in ("queued", "running"):
        return {"status": "running"}
    if job["status"] != "complete":
        return {"status": "failed", "packages": [], "match": None}
    wanted = _PACKAGE_QUERIES[batch_id]
    packages = []
    for line in job["logs"]:
        if line.startswith("[output] PKG|"):
            parts = line[len("[output] PKG|"):].split("|")
            if len(parts) >= 4:
                try:
                    size = int(parts[2])
                except ValueError:
                    continue
                if size<=0 or not re.fullmatch('DoseWatch-[a-fA-F0-9]{32}',parts[0]) or not re.fullmatch('[a-fA-F0-9]{16}',parts[1]):continue
                packages.append({"folder": parts[0], "url_hash": parts[1].upper(), "zip_bytes": size, "created": parts[3] if len(parts) > 3 else ""})
    match = next((p for p in packages if p["url_hash"] == wanted), None)
    return {"status": "done", "packages": packages, "match": match}


@app.get("/api/batches/{batch_id}")
def batch_status(batch_id: str) -> dict:
    if not re.fullmatch('[a-f0-9]{12}',batch_id): raise HTTPException(404,'Operation not found.')
    with _JOBS_LOCK:
        if batch_id not in _BATCHES:
            restored=[job for job in vm_history.search() if job.get('batch_id')==batch_id]
            if not restored: raise HTTPException(404, "Operation not found; refresh current operations to choose a saved job.")
            for job in restored:
                job.setdefault('logs',[])
                job.setdefault('steps',[{'id':key,'label':label,'status':'pending'} for key,label in STEPS.get(job['operation'],[])])
                _JOBS.setdefault(job['id'],job)
            _BATCHES[batch_id]={'id':batch_id,'operation':restored[0]['operation'],'job_ids':[j['id'] for j in restored]}
        batch = copy.deepcopy(_BATCHES[batch_id])
        batch["jobs"] = [copy.deepcopy(_JOBS[jid]) for jid in batch["job_ids"]]
    batch['validation'] = manual_workflows.batch_validation(batch['jobs'])
    for job in batch["jobs"]:
        try:
            job["fixes"] = diagnose_job(job)
        except Exception:  # diagnosis is advisory; it must never break status polling
            job["fixes"] = []
    return batch


@app.get("/api/jobs/{job_id}")
def job_status(job_id: str) -> dict:
    with _JOBS_LOCK:
        job = _JOBS.get(job_id)
        if not job:
            raise HTTPException(404, "Job not found or DevHub was restarted.")
        return copy.deepcopy(job)


@app.get("/api/operations")
def operations(active_only: bool = False) -> JSONResponse:
    if active_only:
        with _JOBS_LOCK:
            active = [{key:job.get(key) for key in ('id','batch_id','host','operation','status')} for job in _JOBS.values() if job['status'] in job_controls.ACTIVE]
        return JSONResponse({'jobs':active},headers={'Cache-Control':'no-store'})
    records = {job["id"]:job for job in vm_history.recent()}
    with _JOBS_LOCK:
        records.update({job["id"]:copy.deepcopy(job) for job in list(_JOBS.values())[-60:]})
    jobs = sorted(records.values(), key=lambda job:job["created_at"])[-60:]
    return JSONResponse({"jobs": jobs}, headers={"Cache-Control": "no-store"})


class VMRecord(BaseModel):
    host: str = Field(min_length=1, max_length=253)
    label: str = Field(default="", max_length=100)


@app.post("/api/vms")
def save_vm(request: VMRecord) -> dict:
    _validate_common(TargetIn(host=request.host))
    vm_history.add_vm(request.host, request.label.strip())
    return {"status":"saved"}


@app.get("/api/vms")
def list_vms() -> JSONResponse:
    items=vm_history.list_vms()
    with _JOBS_LOCK:
        for item in items:
            latest=item.get("latest")
            if latest and latest["id"] in _JOBS:
                live=_JOBS[latest["id"]]
                latest.update({key:live[key] for key in ("status","progress")})
    return JSONResponse({"vms":items},headers={"Cache-Control":"no-store"})


@app.get("/api/vms/history")
def vm_operation_history(host: str) -> JSONResponse:
    _validate_common(TargetIn(host=host))
    jobs=vm_history.history(host)
    with _JOBS_LOCK:
        for job in jobs:
            if job["id"] in _JOBS:
                live=_JOBS[job["id"]]
                job.update({key:live[key] for key in ("status","progress")})
    return JSONResponse({"host":host,"jobs":jobs},headers={"Cache-Control":"no-store"})


@app.get("/api/history")
def operation_history(host: str = "", operation: str = "") -> JSONResponse:
    if host:
        _validate_common(TargetIn(host=host))
    if operation and operation not in STEPS:
        raise HTTPException(422, "Unknown operation filter.")
    return JSONResponse({"jobs":vm_history.search(host, operation)}, headers={"Cache-Control":"no-store"})


@app.get('/api/vm/credential-sources')
def credential_sources(host: str) -> JSONResponse:
    _validate_common(TargetIn(host=host))
    jobs = vm_history.history(host)
    with _JOBS_LOCK:
        current = [copy.deepcopy(j) for j in _JOBS.values() if j.get('host', '').casefold().rstrip('.') == host.casefold().rstrip('.')]
    merged = {j['id']: j for j in jobs + current}
    sources = []
    for job in sorted(merged.values(), key=lambda j: j.get('created_at', ''), reverse=True):
        if job.get('operation') != 'install':
            continue
        artifacts = job.get('artifacts', {})
        sources.append({'job_id': job['id'], 'path': artifacts.get('secrets_file', ''),
                        'state': artifacts.get('secrets_state', 'pending'),
                        'version': job.get('installer_metadata', {}).get('version', ''),
                        'windows_username': job.get('windows_username', ''), 'status': job.get('status', '')})
    return JSONResponse({'sources': sources}, headers={'Cache-Control': 'no-store'})


@app.post("/api/jobs/{job_id}/secrets")
def read_job_secrets(job_id: str, request: TargetIn) -> JSONResponse:
    with _JOBS_LOCK:
        job = copy.deepcopy(_JOBS.get(job_id))
    if job is None:
        job = vm_history.job(job_id)
    if not job or job["operation"] != "install":
        raise HTTPException(404, "Installation job not found.")
    if request.host.casefold().rstrip(".") != job["host"].casefold().rstrip("."):
        raise HTTPException(422, "The VM must match this installation job.")
    artifacts = job.get("artifacts", {})
    path = artifacts.get("secrets_file", "")
    if artifacts.get("secrets_state") == "removed" or ntpath.basename(path).casefold() != "secrets.json":
        raise HTTPException(409, "secrets.json is not ready or was removed during staging cleanup.")
    if not request.username and job.get("windows_username"):
        request = request.model_copy(update={"username": job["windows_username"]})
    payload = _payload(request)
    payload["secrets_path"] = path
    try:
        result = subprocess.run(
            [_powershell_path(), "-NoLogo", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", "-"],
            input=_stdin_script(_remote_script(payload, "secrets")), capture_output=True,
            text=True, encoding="utf-8", errors="replace", timeout=45, env=_powershell_env(),
            creationflags=subprocess.CREATE_NO_WINDOW if platform.system() == "Windows" else 0,
        )
        match = re.search(r"^\[DWSECRETS\]([A-Za-z0-9+/=]+)\s*$", result.stdout, re.MULTILINE)
        if result.returncode or not match:
            if "[CREDENTIAL_FILE_MISSING]" in result.stdout + result.stderr:
                raise HTTPException(404, "The recorded secrets.json no longer exists on this VM. Select a newer installation export if the package was removed or replaced. DW 3.4.3 and earlier do not generate this file.")
            # Classify known failures without returning PowerShell output, which can
            # contain the encoded Windows login or the credential file itself.
            failure = result.stdout + result.stderr
            if re.search(r'Access is denied|Logon failure|user name or password is incorrect|unknown user name|0x8007052e', failure, re.I):
                raise HTTPException(502, "Windows access was denied while reading secrets.json. Use the installation's Windows account shown above and its matching saved password, or provide a Windows login with read access.")
            if re.search(r'0x8009030e|TrustedHosts|Kerberos', failure, re.I):
                raise HTTPException(502, "WinRM could not authenticate this Windows login. Use the VM-qualified account recorded for the installation and check this PC's WinRM trust configuration.")
            if re.search(r'cannot connect|WinRM cannot complete|WS-Management service cannot|connection refused|timed out', failure, re.I):
                raise HTTPException(502, "The VM's WinRM endpoint could not be reached. Check the VM connection and WinRM service before reading secrets.json.")
            raise HTTPException(502, "Could not read secrets.json from this VM. Check the Windows credentials, WinRM connection and recorded file path.")
        raw = base64.b64decode(match.group(1), validate=True)
        if len(raw) > 1048576:
            raise ValueError
        document, entries, snapshots = parse_export(raw.decode("utf-8-sig"))
        return JSONResponse({"path": path, "document": document, "entries": entries, "snapshots": snapshots}, headers={"Cache-Control": "no-store", "Pragma": "no-cache"})
    except subprocess.TimeoutExpired:
        raise HTTPException(504, "Reading secrets.json timed out.") from None
    except (OSError, ValueError):
        raise HTTPException(502, "Could not read a valid secrets.json file from the VM.") from None
    finally:
        payload.clear()


# Register after the core runner and validation helpers are defined.
import sys as _sys
manual_workflows.register(app, _sys.modules[__name__])
job_controls.register(_sys.modules[__name__])
upgrades.register(_sys.modules[__name__])
