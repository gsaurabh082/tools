param($Config,[int]$TimeoutSeconds=300,[int]$DuplicateGraceSeconds=30)
$ErrorActionPreference='Stop'
$role=if($Config.role){[string]$Config.role}else{'single'}
$targets=@()
if($role -eq 'single' -or $role -like 'core-*'){$targets+=@{server='DWWildFly';ear='SerphyDose.ear';path='DoseWatch';port=8080}}
if($role -eq 'single' -or $role -like 'link-*'){$targets+=@{server='SLWildFly';ear='SerphyLink.ear';path='SerphyLink';port=9080}}
$deadline=[datetime]::UtcNow.AddSeconds($TimeoutSeconds)
$recovered=$false
$began=[datetime]::UtcNow
$lastNotice=[datetime]::MinValue
while($targets.Count){
    $waiting=@()
    foreach($target in $targets){
        $deployment=Join-Path $Config.install_root ('servers\'+$target.server+'\standalone\deployments\'+$target.ear)
        if(Test-Path -LiteralPath ($deployment+'.failed')){throw ('[APPLICATION_NOT_READY] '+$target.path+' deployment failed. Inspect its server.log before retrying.')}
        $ready=$false
        if(Test-Path -LiteralPath ($deployment+'.deployed')){
            try{
                $response=Invoke-WebRequest -UseBasicParsing -Uri ('http://127.0.0.1:'+$target.port+'/'+$target.path+'/') -TimeoutSec 10
                $ready=[int]$response.StatusCode -ge 200 -and [int]$response.StatusCode -lt 400
            }catch{}
        }
        if($ready){Write-Output ('[APPLICATION_READY] '+$target.path+' deployment completed and web page responded. Complete first-run activation/password setup where required.')}
        else{$waiting+=$target}
    }
    if(-not $waiting.Count){break}
    if(-not $recovered -and ($waiting | Where-Object path -eq 'DoseWatch') -and ([datetime]::UtcNow-$began).TotalSeconds -ge $DuplicateGraceSeconds){
        $java=Join-Path $Config.install_root 'JDK\bin\java.exe'
        $duplicates=@(Get-CimInstance Win32_Process | Where-Object {$_.Name -eq 'java.exe' -and $_.ExecutablePath -ieq $java -and $_.CommandLine -match '-DSERVICE_NAME=GE_DoseWatch(?:\s|$)' -and $_.CommandLine -match 'DWWildFly|DWWILD~1'})
        if($duplicates.Count -gt 1){
            $recovered=$true
            Write-Output '[READINESS_REMEDIATION] Duplicate DoseWatch servers detected. Recovering verified processes once; retaining application and messaging data.'
            $repair=[ScriptBlock]::Create([Text.Encoding]::UTF8.GetString([Convert]::FromBase64String('__DW_RECOVERY__')))
            & $repair -InstallRoot $Config.install_root
        }
    }
    if([datetime]::UtcNow -ge $deadline){throw ('[APPLICATION_NOT_READY] Readiness timed out after 5 minutes: '+(($waiting | ForEach-Object {$_.path}) -join ', ')+'. Inspect server.log for database errors or duplicate server processes. Installation is not verified.')}
    if(([datetime]::UtcNow-$lastNotice).TotalSeconds -ge 30){
        Write-Output ('Waiting for application readiness: '+(($waiting | ForEach-Object {$_.path}) -join ', ')+'. Five-minute limit; '+[math]::Max(0,[int]($deadline-[datetime]::UtcNow).TotalSeconds)+' seconds remaining.')
        $lastNotice=[datetime]::UtcNow
    }
    $targets=$waiting
    Start-Sleep -Seconds 5
}
