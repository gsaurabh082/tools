param($c,$op)
$ErrorActionPreference='Stop'
$op=[string]$c.control_action
function Stop-VerifiedTree($process){
    $targetId=$process.Id;$targetTicks=$process.StartTime.ToUniversalTime().Ticks
    try { & taskkill.exe /PID $targetId /T /F 2>&1 | Out-Null } catch {}
    $deadline=[datetime]::UtcNow.AddSeconds(10)
    do{
        $remaining=Get-Process -Id $targetId -ErrorAction SilentlyContinue
        if(-not $remaining){return}
        try{if($remaining.StartTime.ToUniversalTime().Ticks -ne $targetTicks){return}}catch{return}
        Start-Sleep -Milliseconds 200
    }while([datetime]::UtcNow -lt $deadline)
    throw 'The verified operation process is still running. New writes remain locked.'
}
function Emit-Control($state){
    if($op -eq 'refresh'){
        $state.services=@(Get-CimInstance Win32_Service -ErrorAction SilentlyContinue | Where-Object {$_.Name -in @('GE_DoseWatch','GE_DataLink','GE Dose DB','GE_DW_OpenBao','MariaDB','WildFlyDW','WildFlySL')} | Select-Object Name,State)
        $state.listeners=@(Get-NetTCPConnection -State Listen -ErrorAction SilentlyContinue | Where-Object {$_.LocalPort -in @(3306,8080,9080)} | Select-Object -ExpandProperty LocalPort -Unique)
        $state.observed_at=[datetime]::UtcNow.ToString('o')
        $state.installer_processes=@(Get-CimInstance Win32_Process -ErrorAction SilentlyContinue | Where-Object {$_.Name -match '^(DW_windows.*\.exe|msiexec\.exe|uninstall\.exe)$'} | Select-Object Name,ProcessId)
    }
    Write-Output ('[DWCONTROL]'+($state | ConvertTo-Json -Depth 8 -Compress))
}
$id=[string]$c.control_id
if($id -notmatch '^[a-f0-9]{12}$'){throw 'Invalid operation identity.'}
$folder=Join-Path $env:ProgramData ('DoseWatchVmTools\Operations\'+$id)
$ancestor=$folder
while($ancestor -and $ancestor.Length -gt 3){
    if((Test-Path -LiteralPath $ancestor) -and ((Get-Item -LiteralPath $ancestor -Force).Attributes -band [IO.FileAttributes]::ReparsePoint)){throw 'Operation paths cannot traverse junctions.'}
    $ancestor=Split-Path -Parent $ancestor
}
$recordPath=Join-Path $folder 'owner.json'
if(-not(Test-Path -LiteralPath $recordPath -PathType Leaf)){
    $runPath=Join-Path $folder 'run.ps1'
    $unrecorded=@(Get-CimInstance Win32_Process -Filter "Name='powershell.exe'" -ErrorAction SilentlyContinue | Where-Object {$_.CommandLine -and $_.CommandLine.Contains($runPath)})
    if($unrecorded.Count){Emit-Control @{state='unknown';process_running=$true};return}
    # Older installer runs can be identified after a tool update. Discovery pins
    # one exact executable and start time; termination requires that pinned identity.
    $legacy=[string]$c.legacy_installer
    if($legacy -and [IO.Path]::GetFileName($legacy) -match '^DW_windows[^\\/]*\.exe$' -and $c.legacy_after -and $c.legacy_before){
        $after=[datetime]::Parse($c.legacy_after).ToUniversalTime();$before=[datetime]::Parse($c.legacy_before).ToUniversalTime()
        $candidates=@(Get-CimInstance Win32_Process -ErrorAction SilentlyContinue | Where-Object {
            $_.ExecutablePath -ieq $legacy -and $_.CreationDate.ToUniversalTime() -ge $after -and $_.CreationDate.ToUniversalTime() -le $before
        })
        if($candidates.Count -eq 1){
            $native=Get-Process -Id $candidates[0].ProcessId -ErrorAction Stop
            $identity=@{pid=$native.Id;started_ticks=$native.StartTime.ToUniversalTime().Ticks;path=$native.Path}
            if($c.legacy_owner -and ([int]$c.legacy_owner.pid -ne $native.Id -or [long]$c.legacy_owner.started_ticks -ne $native.StartTime.ToUniversalTime().Ticks -or $c.legacy_owner.path -ine $native.Path)){
                if($op -eq 'terminate'){throw 'Legacy installer identity changed. Refresh before terminating.'}
                Emit-Control @{state='untracked';process_running=$false};return
            }
            if($op -eq 'terminate'){
                $pinned=$c.legacy_owner
                if(-not $pinned -or [int]$pinned.pid -ne $native.Id -or [long]$pinned.started_ticks -ne $native.StartTime.ToUniversalTime().Ticks -or $pinned.path -ine $legacy){throw 'Legacy installer identity changed. Refresh before terminating.'}
                Stop-VerifiedTree $native
                Emit-Control @{state='cancelled';process_running=$false};return
            }
            Emit-Control @{state='interrupted';process_running=$true;legacy_owner=$identity};return
        }
        if($op -eq 'terminate' -and $c.legacy_owner -and $candidates.Count -eq 0){Emit-Control @{state='cancelled';process_running=$false};return}
    }
    Emit-Control @{state='untracked'};return
}
$record=Get-Content -LiteralPath $recordPath -Raw | ConvertFrom-Json
if($record.id -cne $id){throw 'Operation ownership record does not match.'}
$owned=$null
if([int]$record.pid -gt 0){$owned=Get-Process -Id ([int]$record.pid) -ErrorAction SilentlyContinue}
$matchesOwner=$false
if($owned){
    $command=Get-CimInstance Win32_Process -Filter "ProcessId=$($owned.Id)"
    $expected=Join-Path $env:SystemRoot 'System32\WindowsPowerShell\v1.0\powershell.exe'
    $matchesOwner=$owned.Path -ieq $expected -and $owned.StartTime.ToUniversalTime().Ticks -eq [long]$record.started_ticks -and $command.CommandLine -and $command.CommandLine.Contains((Join-Path $folder 'run.ps1'))
}
if($op -eq 'terminate' -and $matchesOwner){
    $taskRecord=Join-Path $folder 'task.json'
    if(Test-Path -LiteralPath $taskRecord -PathType Leaf){
        $taskOwner=Get-Content -LiteralPath $taskRecord -Raw | ConvertFrom-Json
        if($taskOwner.name -notmatch '^DW(Install|Dictionary)-[a-f0-9]{32}$'){throw 'Invalid scheduled operation ownership.'}
        $scheduled=Get-ScheduledTask -TaskName $taskOwner.name -ErrorAction SilentlyContinue
        if($scheduled){
            if(-not @($scheduled.Actions | Where-Object {$_.Arguments.Contains([string]$taskOwner.runner)}).Count){throw 'Scheduled task ownership changed.'}
            Stop-ScheduledTask -TaskName $taskOwner.name -ErrorAction Stop
            Unregister-ScheduledTask -TaskName $taskOwner.name -Confirm:$false -ErrorAction Stop
        }
        $since=[datetime]::Parse($taskOwner.started).ToUniversalTime()
        foreach($native in @(Get-CimInstance Win32_Process | Where-Object {
            $_.ExecutablePath -ieq [string]$taskOwner.executable -and $_.CreationDate.ToUniversalTime() -ge $since
        })){
            & taskkill.exe /PID $native.ProcessId /T /F 2>&1 | Out-Null
            if(Get-Process -Id $native.ProcessId -ErrorAction SilentlyContinue){throw 'Scheduled installer process is still running.'}
        }
    }
    New-Item -ItemType File -Path (Join-Path $folder 'terminate.request') -Force | Out-Null
    Stop-VerifiedTree $owned
    $record.state='cancelled'
    $temporary=$recordPath+'.control.tmp'
    [IO.File]::WriteAllText($temporary,($record | ConvertTo-Json -Compress))
    Move-Item -LiteralPath $temporary -Destination $recordPath -Force
    $privateScript=Join-Path $folder 'run.ps1'
    if(Test-Path -LiteralPath $privateScript -PathType Leaf){Remove-Item -LiteralPath $privateScript -Force -ErrorAction Stop}
}elseif($record.state -in @('running','starting','unknown') -and -not $matchesOwner){$record.state='interrupted'}
Emit-Control @{state=$record.state;step=$record.step;exit_code=$record.exit_code;process_running=($matchesOwner -and $record.state -ne 'cancelled')}
