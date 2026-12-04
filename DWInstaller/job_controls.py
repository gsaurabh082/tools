"""Operation ownership, persisted checkpoints and reviewed resume requests."""
import base64
import copy
import json
import re
import subprocess
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from urllib.parse import urlsplit

from fastapi import HTTPException
from pydantic import BaseModel, Field

ACTIVE = ('queued', 'running', 'cancelling', 'termination_failed')
STARTED_AT = datetime.now(timezone.utc).isoformat()
INSTALL_STEPS = ('connect','tools','download','extract','configure','vendor','database','secrets','cleanup')
SAFE_SETTINGS = ('installation_mode','upgrade_target_version','upgrade_from_version','upgrade_backup_reference','resume_from','unattended','replace_drives','preserve_generated_secrets','staging_dir','install_root',
                 'data_dir','jms_dir','esb_dir','system_id','serial_number','package_md5','apply_root_grant',
                 'mysql_path','mysql_host','mysql_port','cleanup_staging','allow_untrusted_cert','force_download',
                 'install_chrome','install_heidisql','install_notepadpp','secrets_path')


def public_settings(payload):
    result = {key:payload[key] for key in SAFE_SETTINGS if key in payload}
    url = str(payload.get('zip_url',''))
    try: parsed = urlsplit(url)
    except ValueError: return result
    if parsed.scheme in ('http','https') and not parsed.username and not parsed.password and not parsed.query:
        result['zip_url'] = url
    return result


def remote_control(core, job, action, username='', password=''):
    if not username and not password:
        with core._JOBS_LOCK:
            running=core._RUN_PAYLOADS.get(job['id'],{})
            username=running.get('username','');password=running.get('password','')
    payload = core._payload(core.TargetIn(host=job['host'],username=username or job.get('windows_username',''),password=password))
    payload.update(control_id=job['id'],control_action=action)
    if job.get('operation')=='install':
        payload.update(legacy_installer=job.get('artifacts',{}).get('installer_file',''),
                       legacy_after=job.get('created_at',''),legacy_before=job.get('legacy_before',STARTED_AT),
                       legacy_owner=job.get('legacy_owner'))
    script = core._remote_script(payload,'control')
    start = script.index('$remoteBlock = {')
    end = script.index('\n$httpsOptions = ', start)
    source = (core.ROOT/'scripts'/'operation-control.ps1').read_text(encoding='utf-8')
    script = script[:start] + '$remoteBlock = {\n' + source + '\n}\n' + script[end:]
    try:
        result = subprocess.run([core._powershell_path(),'-NoProfile','-NonInteractive','-ExecutionPolicy','Bypass','-Command','-'],
                                input=core._stdin_script(script),capture_output=True,text=True,encoding='utf-8',errors='replace',
                                env=core._powershell_env(),timeout=65,
                                creationflags=subprocess.CREATE_NO_WINDOW if core.platform.system()=='Windows' else 0)
        match = re.search(r'^\[DWCONTROL\](.*)$',result.stdout,re.MULTILINE)
        if result.returncode or not match:
            core.log.warning('VM control failed for %s: %s',job['id'],core._redact((result.stdout+'\n'+result.stderr)[-2500:],payload))
            raise HTTPException(502,'Could not confirm VM process state. Check the selected saved Windows login and WinRM; the operation remains locked.')
        return json.loads(match.group(1))
    except subprocess.TimeoutExpired:
        raise HTTPException(504,'VM process-state check timed out. The operation remains locked.') from None
    finally:
        payload.clear()


class ControlRequest(BaseModel):
    username: str = Field(default='',max_length=255)
    password: str = Field(default='',max_length=512)


class ResumeRequest(ControlRequest):
    step: str = Field(min_length=1,max_length=32)
    settings: dict = Field(default_factory=dict)
    targets: list[dict] = Field(default_factory=list,max_length=30)


def register(core):
    def get_job(job_id):
        with core._JOBS_LOCK:
            job = copy.deepcopy(core._JOBS.get(job_id))
        job = job or core.vm_history.job(job_id)
        if not job: raise HTTPException(404,'Operation not found.')
        return job

    def save(job):
        with core._JOBS_LOCK:
            core._JOBS[job['id']] = job
            core.vm_history.record(job)

    @core.app.post('/api/jobs/{job_id}/terminate')
    def terminate(job_id:str, request:ControlRequest):
        if core.PREVIEW_READ_ONLY: raise HTTPException(409,'This preview cannot terminate VM work.')
        job=get_job(job_id)
        if job['status'] not in ACTIVE and job['status']!='interrupted':
            return {'job':job,'message':'Operation has already ended.'}
        if job['status']=='queued':
            with core._JOBS_LOCK:
                if core._JOBS[job_id]['status']=='queued':
                    core._CANCEL_REQUESTS.add(job_id)
                    core._JOBS[job_id]['status']='cancelled'
                    core._JOBS[job_id]['logs'].append('Terminated before execution. No VM work started.')
                    core.vm_history.record(core._JOBS[job_id])
                    return {'job':copy.deepcopy(core._JOBS[job_id]),'message':'Queued operation terminated.'}
            job=get_job(job_id)
        if not job.get('controlled') and not job.get('legacy_owner'):
            raise HTTPException(409,'This older operation has no process ownership record. Refresh its state; the tool will not stop an untracked VM process.')
        with core._JOBS_LOCK:
            if job_id in core._RUN_PAYLOADS and job_id not in core._REMOTE_STARTED:
                core._CANCEL_REQUESTS.add(job_id)
                core._JOBS[job_id]['status']='cancelled'
                core._JOBS[job_id]['logs'].append('Terminated during preparation. VM execution had not started.')
                core.vm_history.record(core._JOBS[job_id])
                return {'job':copy.deepcopy(core._JOBS[job_id]),'message':'Terminated before VM execution.'}
        with core._JOBS_LOCK:
            core._CANCEL_REQUESTS.add(job_id)
            core._JOBS.setdefault(job_id,job)['status']='cancelling'
            core.vm_history.record(core._JOBS[job_id])
        try:
            state=remote_control(core,job,'terminate',request.username,request.password)
            if state['state'] in ('untracked','running','starting','unknown') or state.get('process_running'):
                raise HTTPException(409,'VM termination could not be confirmed. Refresh and retry; new writes remain blocked.')
        except HTTPException:
            with core._JOBS_LOCK:
                if core._JOBS[job_id]['status'] in ACTIVE:
                    core._JOBS[job_id]['status']='termination_failed';core.vm_history.record(core._JOBS[job_id])
            raise
        job=get_job(job_id)
        job['status']='cancelled' if state['state']=='cancelled' else state['state']
        job['finished_at']=datetime.now(timezone.utc).isoformat()
        job.setdefault('logs',[]).append('VM process termination checked. Completed changes were not rolled back. Refresh VM state before resuming; Windows Installer transactions may need time to settle.')
        save(job)
        return {'job':job,'message':'Tracked operation ended. Completed VM changes were not rolled back.'}

    @core.app.post('/api/batches/{batch_id}/refresh')
    def refresh(batch_id:str, request:ControlRequest):
        batch=core.batch_status(batch_id)
        def check(job):
            try:
                if job['operation']=='install':job.setdefault('legacy_before',STARTED_AT)
                state=remote_control(core,job,'refresh',request.username,request.password)
                job['live_state']=state
                if state.get('legacy_owner'):job['legacy_owner']=state['legacy_owner']
                job['refreshed_at']=datetime.now(timezone.utc).isoformat()
                job['process_checked_at']=job['refreshed_at']
                job['remote_process_running']=bool(state.get('process_running'))
                if state.get('process_running'):job['status']='running'
                if job.get('legacy_owner') and job['status'] in (*ACTIVE,'interrupted') and state['state']=='untracked' and not state.get('process_running'):job['status']='interrupted'
                if job.get('controlled') and not state.get('process_running') and state['state'] in ('complete','failed','cancelled','interrupted'):
                    # Active workers finalize their own structured reports and exit status.
                    with core._JOBS_LOCK: monitored=job['id'] in core._RUN_PROCESSES
                    if not monitored:
                        job['status']=state['state'];job['exit_code']=state.get('exit_code')
                        if job['status']=='complete' and job['operation'] not in ('install','uninstall','tools','command','dictionary'):
                            job['status']='interrupted'
                        if job['status']=='complete':job['progress']=100
                if state.get('step'):job['checkpoint']=state['step']
                with core._JOBS_LOCK:
                    current=core._JOBS.setdefault(job['id'],job)
                    for key in ('live_state','refreshed_at','process_checked_at','remote_process_running'):current[key]=job[key]
                    if job.get('legacy_owner'):current['legacy_owner']=job['legacy_owner']
                    if job.get('legacy_before'):current['legacy_before']=job['legacy_before']
                    if job['id'] not in core._RUN_PROCESSES and current['status']!='queued':
                        for key in ('status','exit_code','progress','checkpoint'):
                            if key in job:current[key]=job[key]
                    core.vm_history.record(current)
                    job=copy.deepcopy(current)
            except HTTPException as error:
                job['refresh_error']=error.detail
            return job
        with ThreadPoolExecutor(max_workers=4) as pool:
            batch['jobs']=list(pool.map(check,batch['jobs']))
        return batch

    @core.app.post('/api/jobs/{job_id}/resume')
    def resume(job_id:str, request:ResumeRequest):
        job=get_job(job_id)
        if job['status'] in ACTIVE: raise HTTPException(409,'Terminate the active operation or wait for it to finish before resuming.')
        if job['operation']!='install':raise HTTPException(422,'Step resume applies to DoseWatch installation. Review and rerun other operations from their own setup.')
        if request.step not in INSTALL_STEPS:raise HTTPException(422,'Unknown installation step.')
        settings={**job.get('resume_settings',{}),**request.settings,'host':'options','resume_from':request.step}
        if request.step not in ('database','secrets','cleanup') and not settings.get('zip_url'):
            raise HTTPException(422,'Enter the original package URL for this checkpoint. A different release is not selected automatically.')
        artifacts=job.get('artifacts',{})
        if request.step in ('database','secrets','cleanup') and not settings.get('secrets_path'):
            settings['secrets_path']=artifacts.get('secrets_file','')
        # A cleanup retry never enables deletion on behalf of the user.
        targets=request.targets or [{'host':job['host'],'role':job.get('role','single'),
                                     'username':request.username or job.get('windows_username',''),'password':request.password}]
        distributed=any(t.get('role','single')!='single' for t in targets)
        if job.get('role','single')!='single' and not request.targets:
            raise HTTPException(422,'Review the complete distributed deployment and supply all server roles before resuming.')
        batch=core.create_batch(core.BatchIn(operation='install',topology='distributed' if distributed else 'independent',
                                             targets=targets,install=core.InstallIn(**settings)))
        with core._JOBS_LOCK:
            for jid in batch['job_ids']:
                core._JOBS[jid]['resumed_from_job']=job_id;core._JOBS[jid]['resume_step']=request.step
                if request.step in ('database','secrets','cleanup') and job.get('installer_metadata'):
                    core._JOBS[jid]['installer_metadata']=copy.deepcopy(job['installer_metadata'])
                core.vm_history.record(core._JOBS[jid])
        return batch
