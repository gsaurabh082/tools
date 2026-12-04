$ErrorActionPreference='Stop'
$c=[Text.Encoding]::UTF8.GetString([Convert]::FromBase64String('__PAYLOAD__')) | ConvertFrom-Json
$user=$c.username
if($user.StartsWith('.\')){$user=$c.host+'\'+$user.Substring(2)}
$credential=[Management.Automation.PSCredential]::new($user,(ConvertTo-SecureString $c.password -AsPlainText -Force))
$options=New-PSSessionOption -OpenTimeout 10000 -OperationTimeout 20000
$rebootOptions=@{ComputerName=$c.host;Credential=$credential;Authentication='Negotiate';SessionOption=$options;ErrorAction='Stop'}
try{
    Write-Output '[DWSTEP:connect] Checking the VM before its requested reboot'
    try{$boot=Invoke-Command @rebootOptions -ScriptBlock {(Get-CimInstance Win32_OperatingSystem).LastBootUpTime.ToUniversalTime().Ticks}}
    catch{
        if($_.Exception.Message -notmatch '0x8009030e'){throw}
        $rebootOptions.UseSSL=$true
        $rebootOptions.SessionOption=New-PSSessionOption -OpenTimeout 10000 -OperationTimeout 20000 -SkipCACheck -SkipCNCheck -SkipRevocationCheck
        $boot=Invoke-Command @rebootOptions -ScriptBlock {(Get-CimInstance Win32_OperatingSystem).LastBootUpTime.ToUniversalTime().Ticks}
    }
    Write-Output '[DWSTEP:inspect] Sending one reboot request; waiting for a new boot and role services'
    Invoke-Command @rebootOptions -ScriptBlock {
        $identity=[Security.Principal.WindowsIdentity]::GetCurrent()
        if(-not ([Security.Principal.WindowsPrincipal]::new($identity)).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)){throw 'Administrator access is required for reboot.'}
        & "$env:SystemRoot\System32\shutdown.exe" /r /t 10 /d p:4:1 /c 'DoseWatch manual workflow: requested maintenance reboot'
        if($LASTEXITCODE -ne 0){throw 'The VM did not accept the reboot request.'}
    } | Out-Null
    $deadline=[DateTime]::UtcNow.AddMinutes(18);$ready=$false;$newBoot=$false
    while([DateTime]::UtcNow -lt $deadline){
        Start-Sleep -Seconds 8
        try{
            $state=Invoke-Command @rebootOptions -ArgumentList $boot,$c.role,$c.db_port,$c.dw_port,$c.dl_port,$c.https,$c.mysql_path,$c.install_root,$c.db_user,$c.db_password,$c.host -ScriptBlock {
                param($old,$role,$db,$dw,$dl,$https,$mysqlPath,$installRoot,$dbUser,$dbPassword,$webHost)
                $current=(Get-CimInstance Win32_OperatingSystem).LastBootUpTime.ToUniversalTime().Ticks
                if($current -eq $old){return @{rebooted=$false;ready=$false}}
                $ports=if($role -eq 'database'){@($db)}elseif($role -like 'core-*'){@($dw)}elseif($role -like 'link-*'){@($dl)}else{@($db,$dw,$dl)}
                $all=$true
                foreach($port in $ports){if(-not @(Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue).Count){$all=$false}}
                if($role -in @('database','single')){
                    $database=@(Get-Service | Where-Object {$_.Name -match '^(MariaDB|GE Dose DB|mysql56)$'})
                    if(-not @($database | Where-Object Status -eq 'Running').Count){$all=$false}
                    $mysql=if($mysqlPath){$mysqlPath}else{@(Get-ChildItem -LiteralPath $installRoot -Filter mysql.exe -File -Recurse -Depth 5 -ErrorAction SilentlyContinue | Select-Object -First 1 | Select-Object -ExpandProperty FullName)[0]}
                    if(-not $mysql){$all=$false}else{
                        $psi=[Diagnostics.ProcessStartInfo]::new();$psi.FileName=$mysql;$psi.UseShellExecute=$false;$psi.CreateNoWindow=$true;$psi.RedirectStandardOutput=$true;$psi.RedirectStandardError=$true
                        $psi.Arguments="--protocol=tcp --host=127.0.0.1 --port=$db --user=$dbUser --connect-timeout=4 --batch --skip-column-names --execute=""SELECT 1;"""
                        $psi.EnvironmentVariables['MYSQL_PWD']=[string]$dbPassword
                        $query=$null
                        try{$query=[Diagnostics.Process]::Start($psi);if(-not $query.WaitForExit(6000)){$query.Kill();$all=$false}elseif($query.ExitCode -ne 0 -or $query.StandardOutput.ReadToEnd().Trim() -ne '1'){$all=$false}}
                        finally{$psi.EnvironmentVariables.Remove('MYSQL_PWD');if($query){$query.Dispose()}}
                    }
                }
                foreach($web in @(@{on=$role -eq 'single' -or $role -like 'core-*';port=$dw;path='DoseWatch'},@{on=$role -eq 'single' -or $role -like 'link-*';port=$dl;path='SerphyLink'})){
                    if($web.on){$probeHost=if($https){$webHost}else{'localhost'};try{Invoke-WebRequest -Uri "$(if($https){'https'}else{'http'})://${probeHost}:$($web.port)/$($web.path)/" -UseBasicParsing -TimeoutSec 5 | Out-Null}catch{$all=$false}}
                }
                return @{rebooted=$true;ready=$all}
            }
            $newBoot=[bool]$state.rebooted
            if($state.rebooted -and $state.ready){$ready=$true;break}
        }catch{Write-Output 'Waiting for WinRM and the configured role services...'}
    }
    $checks=@(@{name='New boot confirmed';status=$(if($newBoot){'pass'}else{'fail'});detail='Compared LastBootUpTime with the pre-reboot value.'},
        @{name='Role services and web readiness';status=$(if($ready){'pass'}else{'fail'});detail='Database requires a running service, listener and SELECT 1 using mysql.exe and the selected database login. Core/DataLink require successful HTTP responses. Review application acceptance separately.'})
    Write-Output '[DWSTEP:report] Reboot readiness result'
    Write-Output ('[DWMANUAL]'+(@{title='Reboot and readiness';checks=$checks} | ConvertTo-Json -Depth 8 -Compress))
    if(-not $ready){throw 'Reboot readiness timed out. Later servers in this deployment will not be restarted.'}
}catch{Write-Output ('Reboot workflow failed: '+$_.Exception.Message);exit 1}
