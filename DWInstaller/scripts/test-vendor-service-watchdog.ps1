$ErrorActionPreference='Stop'
$global:dwWatchServiceState='Stop Pending';$global:dwWatchProcessPath='C:\SerphyDose\servers\core-service.exe';$global:dwWatchProcessName='core-service.exe';$global:dwWatchKilled=0
function Get-CimInstance {param($ClassName,$Filter,$ErrorAction)
    if($ClassName -eq 'Win32_Service'){
        if($Filter -match 'GE_DataLink'){return $null}
        return [pscustomobject]@{State=$global:dwWatchServiceState;ProcessId=4242}
    }
    return [pscustomobject]@{Name=$global:dwWatchProcessName;ExecutablePath=$global:dwWatchProcessPath}
}
function Stop-Process {param($Id,[switch]$Force,$ErrorAction) if($Id -ne 4242){throw 'Wrong process.'};$global:dwWatchKilled++;$global:dwWatchServiceState='Stopped'}
function Get-Service {param($Name,$ErrorAction) $s=[pscustomobject]@{};$s | Add-Member ScriptMethod WaitForStatus {param($status,$timeout) if($global:dwWatchServiceState -ne 'Stopped'){throw 'Not stopped.'}};return $s}
$watch=Join-Path $PSScriptRoot 'vendor-service-watchdog.ps1'
$state=@{};$start=[datetime]::UtcNow
& $watch $state 'C:\SerphyDose' $start
& $watch $state 'C:\SerphyDose' $start.AddSeconds(119)
if($global:dwWatchKilled){throw 'Recovered before the graceful-stop deadline.'}
& $watch $state 'C:\SerphyDose' $start.AddSeconds(120)
if($global:dwWatchKilled -ne 1){throw 'Dedicated hung service was not recovered.'}
foreach($path in @('C:\Windows\System32\svchost.exe','C:\SerphyDose-Other\service.exe')){
    $state=@{};$global:dwWatchServiceState='Stop Pending';$global:dwWatchProcessPath=$path;$rejected=$false
    & $watch $state 'C:\SerphyDose' $start
    try{& $watch $state 'C:\SerphyDose' $start.AddSeconds(120)}catch{$rejected=$true}
    if(-not $rejected -or $global:dwWatchKilled -ne 1){throw 'An unrelated process was eligible for recovery.'}
}
Write-Output 'PASS: graceful deadline, dedicated service recovery and unrelated process protection.'
