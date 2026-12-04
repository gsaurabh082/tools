"""Read-only upgrade inspection. Installation still uses the vendor's update wizard."""
import json
import platform
import re
import subprocess
from fastapi import HTTPException
from fastapi.responses import JSONResponse
from pydantic import Field


def register(core):
    class Recovery(core.TargetIn):
        action: str

    @core.app.post('/api/vm/recovery')
    def recover(request: Recovery):
        core._validate_common(request)
        if request.action == 'restart-dw':
            command=(core.ROOT/'scripts'/'recover-dosewatch-service.ps1').read_text(encoding='utf-8')
            import base64
            ready=(core.ROOT/'scripts'/'wait-application-ready.ps1').read_text(encoding='utf-8').replace('__DW_RECOVERY__',base64.b64encode(command.encode('utf-8')).decode('ascii'))
            command='& {\n'+command+'\n}\n& {\n'+ready+"\n} ([pscustomobject]@{install_root='C:\\SerphyDose';role='single'})" 
            command="& {\n"+(core.ROOT/'scripts'/'readiness-deadline.ps1').read_text(encoding='utf-8').replace('__READINESS_BODY__',base64.b64encode(command.encode('utf-8')).decode('ascii'))+"\n} ([pscustomobject]@{})"
        elif request.action == 'readiness':
            command=r'''$ErrorActionPreference='Continue'
Get-Service GE_DoseWatch,GE_DataLink | Select-Object Name,Status | Format-Table | Out-String | Write-Output
Get-CimInstance Win32_Process | Where-Object {$_.Name -eq 'java.exe' -and $_.CommandLine -match '-DSERVICE_NAME=GE_DoseWatch(?:\s|$)'} | Select-Object ProcessId,CreationDate | Format-Table | Out-String | Write-Output
foreach($web in @(@{port=8080;path='DoseWatch'},@{port=9080;path='SerphyLink'})){
try{$r=Invoke-WebRequest -UseBasicParsing -Uri "http://127.0.0.1:$($web.port)/$($web.path)/" -TimeoutSec 12
Write-Output ($web.path+' HTTP '+$r.StatusCode)
if($r.Content -match 'id="licenseForm"'){Write-Output 'Core activation is required. Open DoseWatch and enter the supplied license.'}
}catch{Write-Output ($web.path+' is not ready. Inspect application deployment and server.log.')}}
Get-ChildItem C:\SerphyDose\servers\DWWildFly\standalone\deployments -File | Select-Object Name,LastWriteTime | Format-Table | Out-String | Write-Output
'''
        else:
            raise HTTPException(422,'Unknown recovery action.')
        return core.create_batch(core.BatchIn(operation='command',targets=[core.BatchTarget(host=request.host,username=request.username,password=request.password)],command=core.CommandIn(command=command,timeout_seconds=900 if request.action == 'restart-dw' else 180)))

    class Inspect(core.TargetIn):
        defaults_section = 'install'
        install_root: str = Field(default=r'C:\SerphyDose', max_length=260)
        staging_dir: str = Field(default=r'C:\DWInstall', max_length=260)
        backup_dir: str = Field(default='', max_length=260)
        role: str = 'single'

    @core.app.post('/api/vm/installation')
    def inspect(request: Inspect):
        core._validate_common(request)
        core._validate_windows_folder(request.install_root, 'Existing installation root')
        core._validate_windows_folder(request.staging_dir, 'Staging folder')
        if request.backup_dir: core._validate_windows_folder(request.backup_dir, 'Backup folder')
        if request.role not in ('single','database','core-master','core-slave','link-master','link-slave'):
            raise HTTPException(422, 'Unknown server role.')
        payload=core._payload(request)
        payload.update({'install_root':request.install_root,'role':request.role,'staging_dir':request.staging_dir,'backup_dir':request.backup_dir})
        try:
            result=core.subprocess.run([core._powershell_path(), '-NoLogo', '-NoProfile', '-NonInteractive', '-ExecutionPolicy', 'Bypass', '-Command', '-'],
                input=core._stdin_script(core._remote_script(payload, 'upgrade-inspect')),capture_output=True,text=True,
                encoding='utf-8',errors='replace',timeout=45,env=core._powershell_env(),
                creationflags=subprocess.CREATE_NO_WINDOW if platform.system()=='Windows' else 0)
            match=re.search(r'^\[DWUPGRADE\](\{[^\r\n]+\})\s*$',result.stdout,re.MULTILINE)
            if result.returncode or not match:
                raise HTTPException(502, 'Could not inspect the existing DoseWatch version. Check the installation root, server role and Windows login. No changes were made.')
            data=json.loads(match.group(1))
            return JSONResponse({key:data.get(key) for key in ('version','application_release','install_root','role','source','backup_reference','backup_modified')},headers={'Cache-Control':'no-store'})
        except subprocess.TimeoutExpired:
            raise HTTPException(504, 'VM inspection timed out. No changes were made.') from None
        except (OSError,ValueError,KeyError):
            raise HTTPException(502, 'VM inspection did not return valid installation details.') from None
        finally:
            payload.clear()
