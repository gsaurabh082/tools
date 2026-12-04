$ErrorActionPreference='Stop'
$root=[IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..\tmp'))
$fixture=Join-Path $root ('control-fixture-'+[guid]::NewGuid().ToString('N'))
if(-not $fixture.StartsWith($root+'\',[StringComparison]::OrdinalIgnoreCase)){throw 'Invalid fixture location.'}
$global:dwControlFixtureRoot=$fixture
$global:dwControlAlive=$true;$global:dwControlKilled=0;$global:dwControlTicks=[datetime]::UtcNow.AddMinutes(-5).Ticks
$global:dwControlLegacy=$false;$global:dwControlCandidates=1
$id='aaaaaaaaaaaa'
$folder=Join-Path $fixture ('DoseWatchVmTools\Operations\'+$id)
$owner=Join-Path $folder 'owner.json'
$global:dwControlCommand='powershell.exe -File "'+(Join-Path $folder 'run.ps1')+'"'
$global:dwControlProcessPath=Join-Path $env:SystemRoot 'System32\WindowsPowerShell\v1.0\powershell.exe'
# The workspace is under OneDrive; filesystem traversal protection is tested in
# production scripts, while this fixture mocks directory attributes only.
function Get-Item {param($LiteralPath,[switch]$Force) return [pscustomobject]@{Attributes=[IO.FileAttributes]::Normal}}
function Get-Process {param($Id,$ErrorAction)
    if(-not $global:dwControlAlive){return $null}
    $p=[pscustomobject]@{Id=4242;Path=$global:dwControlProcessPath;StartTime=[datetime]::new($global:dwControlTicks,[DateTimeKind]::Utc)}
    $p | Add-Member ScriptMethod WaitForExit {param($ms) return $true};return $p
}
function Get-CimInstance {param($ClassName,$Filter,$ErrorAction)
    if($ClassName -eq 'Win32_Service'){return @()}
    if($global:dwControlLegacy -and $Filter -like 'Name=*'){return @()}
    if($Filter){return [pscustomobject]@{CommandLine=$global:dwControlCommand}}
    if($global:dwControlLegacy){
        for($i=0;$i -lt $global:dwControlCandidates;$i++){
            [pscustomobject]@{ProcessId=4242;ExecutablePath=$global:dwControlProcessPath;CreationDate=[datetime]::new($global:dwControlTicks,[DateTimeKind]::Utc);Name='DW_windows-x64_3.4.3.exe'}
        }
    }
}
function Get-NetTCPConnection {param($State,$ErrorAction) return @()}
function taskkill.exe {param([Parameter(ValueFromRemainingArguments=$true)]$Arguments) $global:dwControlAlive=$false;$global:dwControlKilled++;$global:LASTEXITCODE=0}
$code=(Get-Content -LiteralPath (Join-Path $PSScriptRoot 'operation-control.ps1') -Raw).Replace('$env:ProgramData','$global:dwControlFixtureRoot')
$control=[ScriptBlock]::Create($code)
function Run-Control($config){
    $output=@(& $control $config 'control')
    $line=@($output | Where-Object {$_ -like '[[]DWCONTROL[]]*'})[-1]
    if(-not $line){throw 'No control report.'}
    return $line.Substring('[DWCONTROL]'.Length) | ConvertFrom-Json
}
function Write-Record([long]$Ticks){
    @{id=$id;pid=4242;started_ticks=$Ticks;state='running';step='vendor';exit_code=$null} | ConvertTo-Json | Set-Content -LiteralPath $owner
}
try{
    New-Item -ItemType Directory -Path $folder -Force | Out-Null
    $c=[pscustomobject]@{control_id=$id;control_action='terminate'}
    Write-Record ($global:dwControlTicks-1)
    $result=Run-Control $c
    if($global:dwControlKilled -or $result.state -ne 'interrupted'){throw 'A recycled PID was eligible for termination.'}
    Write-Record $global:dwControlTicks
    $global:dwControlCommand='powershell.exe -File "C:\unrelated.ps1"'
    $result=Run-Control $c
    if($global:dwControlKilled){throw 'An unrelated command was eligible for termination.'}
    $global:dwControlCommand='powershell.exe -File "'+(Join-Path $folder 'run.ps1')+'"'
    Write-Record $global:dwControlTicks
    $result=Run-Control $c
    if($global:dwControlKilled -ne 1 -or $result.state -ne 'cancelled'){throw 'The owned process tree was not terminated.'}
    Remove-Item -LiteralPath $owner -Force
    $global:dwControlAlive=$true;$global:dwControlLegacy=$true;$global:dwControlProcessPath='C:\DWInstall\original\package\DW_windows-x64_3.4.3.exe'
    $legacy=[pscustomobject]@{control_id=$id;control_action='refresh';legacy_installer=$global:dwControlProcessPath;legacy_after=[datetime]::UtcNow.AddHours(-1).ToString('o');legacy_before=[datetime]::UtcNow.ToString('o')}
    $discovery=Run-Control $legacy
    if(-not $discovery.legacy_owner -or $global:dwControlKilled -ne 1){throw 'Legacy discovery must pin identity without stopping a process.'}
    $legacy.control_action='terminate';$legacy | Add-Member NoteProperty legacy_owner $discovery.legacy_owner
    $global:dwControlCandidates=2
    $ambiguous=Run-Control $legacy
    if($global:dwControlKilled -ne 1){throw 'Ambiguous legacy installers were eligible for termination.'}
    $global:dwControlCandidates=1;$global:dwControlTicks++
    $rejected=$false
    try{Run-Control $legacy | Out-Null}catch{$rejected=$true}
    if(-not $rejected -or $global:dwControlKilled -ne 1){throw 'Changed legacy PID identity was eligible for termination.'}
    $global:dwControlTicks--
    $result=Run-Control $legacy
    if($global:dwControlKilled -ne 2 -or $result.state -ne 'cancelled'){throw 'Pinned legacy installer was not terminated.'}
    Write-Output 'PASS: owned process termination, PID reuse rejection, exact command identity, legacy pinning and ambiguity checks.'
}finally{
    $resolved=[IO.Path]::GetFullPath($fixture)
    if($resolved.StartsWith($root+'\',[StringComparison]::OrdinalIgnoreCase) -and (Test-Path -LiteralPath $resolved)){
        Remove-Item -LiteralPath $resolved -Recurse -Force
    }
}
