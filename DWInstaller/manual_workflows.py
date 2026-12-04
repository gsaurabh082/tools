"""Version-bound manual workflows, report handling and saved site checklists."""
from __future__ import annotations

import hashlib
import html
from html.parser import HTMLParser
import io
import json
import re
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal
import zipfile
from contextlib import closing

from fastapi import APIRouter, HTTPException
from fastapi.responses import JSONResponse, Response, FileResponse
from pydantic import BaseModel, Field

ROLES = Literal['single', 'database', 'core-master', 'core-slave', 'link-master', 'link-slave']
ACTIONS = ('readiness', 'checksengine', 'diagnostics', 'audit', 'manualentry', 'dbconfig', 'reboot')
READ_ONLY = ('readiness', 'audit', 'diagnostics', 'dbconfig')
STEPS = {action: [('connect', 'Connect to VM'), ('inspect', label), ('report', 'Review results')]
         for action, label in zip(ACTIONS, ('Check manual prerequisites', 'Run vendor Checks Engine',
             'Preserve and collect diagnostics', 'Audit roles and network', 'Configure Manual Entry',
             'Inspect database capacity', 'Restart and wait for readiness'))}
CHECKLIST = [
    ('backup', 'Confirm required backups and recovery location', '5.2', 'before'),
    ('network', 'Confirm fixed IP or DHCP reservation and network access', '5.9–5.11', 'before'),
    ('protection', 'Coordinate endpoint-protection arrangements with site IT', '5.16', 'before'),
    ('readiness', 'Review prerequisite and Checks Engine reports', '5.7', 'before'),
    ('license', 'Activate the Core license and log out / back in', '7.2', 'after'),
    ('listeners', 'Configure used DICOM listeners, AETs and ports on each DataLink', '7.3', 'after'),
    ('stow', 'Configure STOW only if required; verify feature and listener service', '7.4', 'after'),
    ('structures', 'Review domains, facilities and teams with the site', '7.6–7.7', 'after'),
    ('clinical', 'Review SSDE, dose estimate and optional clinical features', '7.8–7.10, 7.18', 'after'),
    ('email', 'Configure SMTP and verify email from the master core', '7.11', 'after'),
    ('identity', 'Complete applicable LDAP / SSO and trusted HTTPS setup', '4.6–4.8', 'after'),
    ('dictionary', 'Verify the latest compatible dictionary update', '6.11', 'after'),
    ('documents', 'Verify Service Manual and SOUP documentation on disk', '6.10.2', 'after'),
    ('acceptance', 'Review logs, services, role audit and application access', '6.10, 7.16', 'after'),
]
CHECKLIST_HELP = {
    'backup':(28,'Confirm database and backup sizing, the backup location and the applicable recovery procedure with the site.',''),
    'network':(34,'Confirm fixed IPv4 addressing or a DHCP reservation; review the role-specific TCP/UDP table and site firewall rules.',''),
    'protection':(39,'Coordinate the installation window and endpoint-protection arrangements with site IT; record completion here.',''),
    'readiness':(31,'Run Checks Engine and review individual results and logs; the manual requires evaluation beyond its status messages.',''),
    'license':(67,'On the primary Core, enter the supplied Core license, select Finish, then log out and log back in.','core'),
    'listeners':(68,'Use each corresponding DataLink to configure its used listeners, AETs and ports. Disable unused listeners and their services. Pixel-data features require the appropriate listener.','link'),
    'stow':(70,'When required, enable DICOM over the web in Feature Management, then start GE DataLink Stow Listener 1 with Automatic (Delayed Start).','link'),
    'structures':(74,'Review patient-identifier domains, facilities and teams with the site before saving these difficult-to-change settings.','core'),
    'clinical':(76,'Have the responsible operator review applicable SSDE, dose-estimate and optional Noise Score settings and supported workflows.','core'),
    'email':(81,'Use the collected SMTP details and verify mail delivery. In a distributed system, email originates from the master Core.','core'),
    'identity':(18,'Collect applicable LDAP/SSO and trusted-certificate information; follow the corresponding configuration documentation.','core'),
    'dictionary':(63,'Use Other tool installation → Dictionaries / HL7. Update once on the master Core, verify MD5 and check the resulting dictionary versions.','core'),
    'documents':(63,'Verify Service Manual and SOUP documentation under the installed Documentation directory on each server.',''),
    'acceptance':(62,'Review unexpected installer/application log entries and validate services, application access and distributed roles before acceptance.','core'),
}


def checklist_help(key):
    page,instruction,application=CHECKLIST_HELP[key]
    return {'page':page,'instruction':instruction,'application':application}


class ManualTarget(BaseModel):
    host: str = Field(min_length=1, max_length=253)
    role: ROLES = 'single'
    username: str = Field(default='', max_length=255)
    password: str = Field(default='', max_length=512)


import operation_defaults


class ManualRun(operation_defaults.SavedDefaults):
    defaults_section = 'manual'
    action: Literal['readiness', 'checksengine', 'diagnostics', 'audit', 'manualentry', 'dbconfig', 'reboot']
    targets: list[ManualTarget] = Field(min_length=1, max_length=30)
    version: Literal['3.4.3']
    username: str = Field(default='', max_length=255)
    password: str = Field(default='', max_length=512)
    profile: Literal['lab', 'site'] = 'lab'
    noise_score: bool = False
    install_root: str = Field(default=r'C:\SerphyDose', max_length=260)
    staging_dir: str = Field(default=r'C:\DWInstall', max_length=260)
    data_dir: str = Field(default=r'C:\DoseWatch_Database', max_length=260)
    jms_dir: str = Field(default=r'C:\jmsLocalRepository', max_length=260)
    backup_dir: str = Field(default='', max_length=260)
    checks_engine_dir: str = Field(default='', max_length=260)
    zip_url: str = Field(default='', max_length=2048)
    package_md5: str = Field(default='', max_length=32)
    my_ini: str = Field(default=r'C:\DoseWatch_Database\my.ini', max_length=260)
    mysql_path: str = Field(default='', max_length=260)
    db_user: str = Field(default='root', min_length=1, max_length=100)
    db_password: str = Field(default='', max_length=512)
    use_saved_db_password: bool = True
    max_connections: int | None = Field(default=None, ge=32, le=10000)
    manual_entry_port: int = Field(default=6080, ge=1, le=65535)
    dw_port: int = Field(default=8080, ge=1, le=65535)
    dl_port: int = Field(default=9080, ge=1, le=65535)
    db_port: int = Field(default=3306, ge=1, le=65535)
    core_servers: int = Field(default=1, ge=1, le=30)
    link_servers: int = Field(default=1, ge=1, le=30)
    https: bool = False
    delayed_start: bool = True
    apply: bool = False
    confirmation: str = Field(default='', max_length=20)
    plan_tokens: dict[str, str] = Field(default_factory=dict, max_length=30)


class ChecklistUpdate(BaseModel):
    host: str = Field(min_length=1, max_length=253)
    version: Literal['3.4.3']
    item: str
    status: Literal['pending', 'done', 'not-applicable']


class ReportHTML(HTMLParser):
    """Keep vendor tables readable without scripts, links, embedded objects or CSS."""
    allowed = {'p', 'div', 'span', 'table', 'thead', 'tbody', 'tr', 'td', 'th',
               'h1', 'h2', 'h3', 'h4', 'ul', 'ol', 'li', 'pre', 'code', 'br', 'b', 'strong', 'em'}
    def __init__(self):
        super().__init__(); self.output = []; self.blocked = 0
    def handle_starttag(self, tag, attrs):
        if tag in ('script', 'style', 'iframe', 'object'): self.blocked += 1
        elif not self.blocked and tag in self.allowed: self.output.append('<' + tag + '>')
    def handle_endtag(self, tag):
        if tag in ('script', 'style', 'iframe', 'object'): self.blocked = max(0, self.blocked - 1)
        elif not self.blocked and tag in self.allowed: self.output.append('</' + tag + '>')
    def handle_data(self, data):
        if not self.blocked: self.output.append(html.escape(data))


def safe_html(source):
    parser = ReportHTML(); parser.feed(source[:160000])
    return '<meta http-equiv="Content-Security-Policy" content="default-src \'none\'">' + ''.join(parser.output)


def scrub(text):
    text = re.sub(r'(?im)([^\r\n]*(?:password|passwd|secret|token|license|authorization|patient)[^:=\r\n]*\s*[:=]\s*)[^\r\n]*', r'\1[redacted]', str(text))
    text = re.sub(r'(?i)(https?://)[^\s/@]+:[^\s/@]+@', r'\1[redacted]@', text)
    return re.sub(r'(https?://[^\s?\"<>]+)\?[^\s\"<>]*', r'\1?[redacted]', text)


def clean_report(raw, payload, redact):
    if not isinstance(raw, dict): raise ValueError('Invalid report')
    def clean(value, depth=0):
        if depth > 9: return None
        if isinstance(value, str): return scrub(redact(value[:180000], payload))
        if isinstance(value, list): return [clean(v, depth+1) for v in value[:200]]
        if isinstance(value, dict): return {str(k)[:80]: clean(v, depth+1) for k,v in list(value.items())[:80]
                                          if not re.search('password|secret|token(?!$)', str(k), re.I)}
        return value if value is None or isinstance(value, (bool, int, float)) else None
    report = clean(raw)
    if re.fullmatch('[a-f0-9]{64}', str(raw.get('plan_token',''))): report['plan_token'] = raw['plan_token']
    for item in report.get('files', []):
        if isinstance(item, dict) and item.get('kind') == 'html': item['content'] = safe_html(item.get('content', ''))
    if payload.get('action') == 'readiness' and isinstance(report.get('facts'), dict):
        report['checks'] = evaluate_readiness(report['facts'], payload) + report.get('checks', [])
    return report


def evaluate_readiness(facts, config):
    checks = []
    def add(label, ok, detail, warning=False):
        checks.append({'name':label, 'status': 'pass' if ok else 'warning' if warning else 'fail', 'detail':detail})
    role, noise = config.get('role', 'single'), config.get('noise_score', False)
    cpu, ram = (12 if noise else 8, 24 if noise else 20) if role == 'single' else (
        (4, 8) if role.startswith('link') else (12 if noise else 8, 16 if noise else 8) if role.startswith('core') else (8, 8))
    add('Supported Windows Server', facts.get('build') in (14393,17763,20348,26100) and 'server' in str(facts.get('os','')).lower(), str(facts.get('os', 'Unknown')))
    add('64-bit OS', facts.get('bits') == 64, f"Detected {facts.get('bits', 'unknown')}-bit")
    add('Desktop Experience', facts.get('gui') is True, 'Windows GUI is required')
    add('CPU capacity', facts.get('cpus', 0) >= cpu, f"{facts.get('cpus', 0)} logical CPUs; {cpu} required for {role}")
    add('CPU clock', facts.get('mhz', 0) >= 2300, f"{facts.get('mhz', 0)} MHz; 2300 MHz recommended", True)
    add('Memory', facts.get('ram_gb', 0) >= ram - .1, f"{facts.get('ram_gb', 0)} GB; {ram} GB required")
    add('US English locales', facts.get('locale', '').lower() == 'en-us' and facts.get('system_locale', '').lower() == 'en-us', 'User and system locale must be en-US')
    add('.NET Framework 4.x', facts.get('dotnet', False) is True, 'Verify installed Windows feature')
    add('Windows activation', facts.get('activated', False) is True, 'Activation status check', True)
    add('Fixed IP', facts.get('dhcp') is False, 'DHCP requires site confirmation of a reservation' if facts.get('dhcp') is not False else 'Static address detected', True)
    add('Time synchronization', facts.get('time_synced') is True, str(facts.get('time_source', 'Unknown time source')), True)
    try:
        remote=datetime.fromisoformat(str(facts.get('utc','')).replace('Z','+00:00'))
        skew=abs((datetime.now(timezone.utc)-remote).total_seconds())
        add('Clock difference',skew<=180,f'{round(skew)} seconds from the controller clock; verify modality clocks with site IT.')
    except (ValueError,TypeError):
        add('Clock difference',False,'Remote UTC time could not be compared with the controller.',True)
    add('Network link', facts.get('link_mbps', 0) >= 1000, f"{facts.get('link_mbps', 0)} Mbit/s; 1000 recommended", True)
    add('No pending reboot', facts.get('pending_reboot') is False, 'Restart may be required before installation', True)
    disks = facts.get('disks', [])
    for key, label, minimum in [('install_root','DoseWatch storage',100), ('jms_dir','JMS storage',200 if noise and role.startswith('link') else 100)]:
        if key == 'jms_dir' and role != 'single' and not role.startswith('link'): continue
        drive = config.get(key, 'C:')[:2].upper()
        disk = next((d for d in disks if d.get('drive','').upper() == drive), {})
        add(label, disk.get('free_gb', 0) >= minimum, f"{drive} has {disk.get('free_gb', 0)} GB free; plan at least {minimum} GB", True)
    drives = [config.get(k, '')[:2].upper() for k in ('install_root','data_dir','jms_dir') if config.get(k)]
    lab=config.get('profile','lab') == 'lab'
    add('Storage layout', lab or len(set(drives + ['C:'])) == len(drives)+1,
        'Lab profile accepts custom drive mapping; this does not establish site sizing.' if lab else 'Site profile expects dedicated volumes separate from the OS.', True)
    if role in ('single','database'):
        backup = config.get('backup_dir','')
        data = next((d for d in disks if d.get('drive','').upper() == config.get('data_dir','C:')[:2].upper()), {})
        target = next((d for d in disks if d.get('drive','').upper() == backup[:2].upper()), {})
        add('Backup capacity', bool(backup) and bool(data) and target.get('free_gb',0) >= data.get('size_gb',0)*1.2,
            'Provision backup capacity at least 20% larger than the database; volume-size comparison is a conservative estimate.', True)
    checks.append({'name':'Site review', 'status':'warning', 'detail':'Confirm GUI, DHCP reservation, firewall rules, backups, endpoint protection and sizing with site IT. A pass report is not installation certification.'})
    return checks


def batch_validation(jobs):
    if not jobs or any(j.get('status') in ('queued','running') for j in jobs): return []
    if len(jobs)>1 and all(j.get('role','single')=='single' for j in jobs): return []
    checks=[]
    if jobs[0].get('operation') == 'readiness' and len(jobs)>1:
        zones={j.get('manual_report',{}).get('facts',{}).get('timezone') for j in jobs}
        known=zones-{None,''}
        checks.append({'name':'Deployment time zones','status':'fail' if len(known)>1 else 'pass' if len(zones)==1 and known else 'warning',
                       'detail':'All DW and database servers must use the same time zone. Observed: '+', '.join(sorted(known))})
    if jobs[0].get('operation') == 'audit':
        for key,label,level in [('client_id','Current JMS client IDs','warning'),('proposed_id','Proposed JMS client IDs','fail'),('proposed_name','Proposed Core JMS client names','fail')]:
            values={}
            for job in jobs:
                for identity in job.get('manual_report',{}).get('identities',[]):
                    value=identity.get(key)
                    if value: values.setdefault(value,[]).append(job['host']+'/'+identity.get('kind',''))
            duplicates=[name+': '+', '.join(owners) for name,owners in values.items() if len(owners)>1]
            if values: checks.append({'name':label,'status':level if duplicates else 'pass','detail':'; '.join(duplicates) if duplicates else 'Unique across the inspected deployment.'})
    return checks


def checklist(path, host, version, update=None):
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path, timeout=15)) as db:
        db.execute('CREATE TABLE IF NOT EXISTS checklist(host TEXT, version TEXT, item TEXT, status TEXT, updated TEXT, PRIMARY KEY(host,version,item))')
        if update:
            db.execute('INSERT OR REPLACE INTO checklist VALUES(?,?,?,?,?)', (host.casefold().rstrip('.'),version,update.item,update.status,datetime.now(timezone.utc).isoformat()))
        saved = {row[0]: {'status':row[1], 'updated_at':row[2]} for row in db.execute('SELECT item,status,updated FROM checklist WHERE host=? AND version=?',(host.casefold().rstrip('.'),version))}
        db.commit()
    return [{'id':key,'label':label,'section':section,'phase':phase, **checklist_help(key), **saved.get(key, {'status':'pending'})} for key,label,section,phase in CHECKLIST]


def register(app, core):
    router = APIRouter(prefix='/api/manual')
    @router.get('/catalog')
    def catalog():
        return {'version':'3.4.3','document':'DOC2954578-8EN','revision':'7','actions':list(ACTIONS),'read_only_preview':core.PREVIEW_READ_ONLY,
                'checklist':[{'id':key,'label':label,'section':section,'phase':phase} for key,label,section,phase in CHECKLIST]}

    @router.get('/reference')
    def reference():
        document=Path.home()/'project'/'DoseWatch-Deliverables'/'DoseWatch Installer'/'resources'/'documentation'/'DOC2954578_Installation_Manual.pdf'
        if not document.is_file(): raise HTTPException(404,'The supplied manual is not available at its recorded local location.')
        return FileResponse(document,media_type='application/pdf',headers={'Content-Disposition':'inline; filename="DW-3.4.3-Rev7.pdf"','Cache-Control':'no-store'})

    @router.post('/run')
    def run(request: ManualRun):
        for field in ('install_root','staging_dir','data_dir','jms_dir','backup_dir','checks_engine_dir','my_ini','mysql_path'):
            if getattr(request,field): core._validate_windows_folder(getattr(request,field), field)
        for field in ('staging_dir','install_root','data_dir','jms_dir','backup_dir'):
            path = getattr(request,field).replace('/','\\')
            if path and re.match(r'^[A-Za-z]:\\(?:Windows|Users|Program Files(?: \(x86\))?|ProgramData)(?:\\|$)', path,re.I):
                raise HTTPException(422,'Choose ordinary product and staging paths outside system directories.')
        if not re.fullmatch(r'[A-Za-z0-9_.-]+',request.db_user): raise HTTPException(422,'Unsupported database username.')
        if request.apply and request.action not in ('audit','dbconfig'): raise HTTPException(422,'Apply is only used for a configuration preview.')
        if request.action in ('manualentry','reboot') and request.confirmation != ('REBOOT' if request.action == 'reboot' else 'START'):
            raise HTTPException(422, 'Confirm the selected VM-changing action.')
        if request.apply and request.confirmation != 'APPLY': raise HTTPException(422, 'Review the preview, then type APPLY.')
        if request.action == 'audit' and request.apply:
            with core._JOBS_LOCK: cached=core.copy.deepcopy(list(core._JOBS.values()))
            previews=[]
            for target in request.targets:
                matches=[job for job in cached if job.get('operation')=='audit' and job.get('host','').casefold().rstrip('.')==target.host.casefold().rstrip('.')
                         and job.get('status') not in ('running','queued') and job.get('manual_report',{}).get('plan_token')==request.plan_tokens.get(target.host)]
                if not matches: raise HTTPException(422,'Run a complete audit preview in this app session before applying.')
                previews.append(matches[-1])
            if any(check['status']=='fail' for check in batch_validation(previews)):
                raise HTTPException(422,'Proposed JMS identities collide across servers. Resolve the deployment plan before applying.')
        if request.zip_url and (not re.fullmatch(r'https://\S+', request.zip_url, re.I) or not re.fullmatch(r'[a-fA-F0-9]{32}',request.package_md5)):
            raise HTTPException(422,'A Checks Engine download requires HTTPS and its expected MD5.')
        if request.zip_url and (url_has_credentials(request.zip_url)): raise HTTPException(422,'Package URLs must not contain a username or password.')
        if len({t.host.casefold().rstrip('.') for t in request.targets}) != len(request.targets): raise HTTPException(422,'Each VM must appear once.')
        if request.action == 'dbconfig' and any(t.role not in ('single','database') for t in request.targets): raise HTTPException(422,'Select only database or single servers for database configuration.')
        if request.action == 'manualentry' and any(t.role not in ('single','core-master','core-slave') for t in request.targets): raise HTTPException(422,'Manual Entry requires a core or single server.')
        peers = [{'host':t.host,'role':t.role} for t in request.targets]
        if any(t.role != 'single' for t in request.targets):
            for role in ('database','core-master','link-master'):
                if sum(t.role == role for t in request.targets) > 1: raise HTTPException(422,'Only one '+role+' is allowed per deployment.')
            if request.action in ('audit','reboot') and not all(any(t.role == role for t in request.targets) for role in ('database','core-master','link-master')):
                raise HTTPException(422,'Distributed audit/reboot requires database, master core and master DataLink targets.')
            if any(t.role == 'single' for t in request.targets): raise HTTPException(422,'Use either standalone targets or one distributed deployment.')
        ordered = sorted(request.targets, key=lambda t: ['database','single','core-master','core-slave','link-master','link-slave'].index(t.role))
        payloads = []
        for target in ordered:
            core._validate_common(core.TargetIn(host=target.host,username=target.username or request.username,password=target.password or request.password))
            data = request.model_dump(exclude={'targets','password','username','plan_tokens'})
            login = core._payload(core.TargetIn(host=target.host,username=target.username or request.username,password=target.password or request.password))
            data.update(login); data['role'] = target.role; data['peers'] = peers
            if request.action == 'audit':
                data['core_servers'] = max(1,sum(p['role'].startswith('core') for p in peers))
                data['link_servers'] = max(1,sum(p['role'].startswith('link') for p in peers))
            data['plan_token'] = request.plan_tokens.get(target.host, '')
            if request.apply and not re.fullmatch('[a-f0-9]{64}', data['plan_token']): raise HTTPException(422,'Run a fresh preview for every selected VM before applying.')
            needs_db_login = request.action == 'dbconfig' or (request.action == 'reboot' and target.role in ('single','database'))
            if not needs_db_login: data['db_password'] = ''
            else:
                data['db_password'] = core.operation_defaults.database_password(request.db_user, data['db_password'], request.use_saved_db_password, section='manual')
            data['read_only'] = request.action in READ_ONLY and not request.apply
            # Diagnostics preserve snapshots on disk; do not overlap them with a write operation.
            if request.action == 'diagnostics': data['read_only'] = False
            payloads.append(data)
        return core._create_jobs(request.action, payloads, parallelism=1, stop_on_failure=request.action == 'reboot' or request.apply)

    @router.get('/checklist')
    def get_checklist(host: str, version: Literal['3.4.3']):
        core._validate_common(core.TargetIn(host=host))
        return JSONResponse({'items':checklist(core.DATA_DIR/'manual.sqlite3',host,version)},headers={'Cache-Control':'no-store'})

    @router.post('/checklist')
    def put_checklist(request: ChecklistUpdate):
        core._validate_common(core.TargetIn(host=request.host))
        if request.item not in {i[0] for i in CHECKLIST}: raise HTTPException(422,'Unknown checklist item.')
        return {'items':checklist(core.DATA_DIR/'manual.sqlite3',request.host,request.version,request)}

    @router.get('/jobs/{job_id}/report.zip')
    def export_report(job_id: str):
        with core._JOBS_LOCK:
            job = core.copy.deepcopy(core._JOBS.get(job_id))
            related=core.copy.deepcopy([j for j in core._JOBS.values() if job and j.get('batch_id')==job.get('batch_id') and j.get('batch_id')])
        if not job or not job.get('manual_report'): raise HTTPException(404,'This report is unavailable. Reports are session-only; export before restarting.')
        job['manual_report']['deployment_validation']=batch_validation(related)
        memory = io.BytesIO()
        with zipfile.ZipFile(memory,'w',zipfile.ZIP_DEFLATED) as archive:
            archive.writestr('report.json', json.dumps(job['manual_report'],indent=2))
            archive.writestr('operation.txt','\n'.join(job.get('logs', [])))
            for index,item in enumerate(job['manual_report'].get('files', [])):
                if not isinstance(item,dict): continue
                name = re.sub(r'[^A-Za-z0-9._-]','_', str(item.get('name','report')))[:100]
                archive.writestr(f'files/{index}-{name}',item.get('content',''))
        return Response(memory.getvalue(), media_type='application/zip',headers={'Cache-Control':'no-store','Content-Disposition':f'attachment; filename="dw-{job_id}-report.zip"'})

    app.include_router(router)


def url_has_credentials(value):
    from urllib.parse import urlsplit
    try:
        url = urlsplit(value)
        return bool(url.username or url.password or not url.hostname)
    except ValueError: return True


def reboot_script(payload):
    """A reboot is sent once; reconnection proves a changed boot time before checking services."""
    import base64
    data = base64.b64encode(json.dumps(payload).encode()).decode()
    return (Path(__file__).parent/'scripts'/'manual-reboot.ps1').read_text(encoding='utf-8').replace('__PAYLOAD__',data)
