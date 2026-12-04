param($c,$op)
$ErrorActionPreference='Stop'
$id=[string]$c.control_id
if($id -notmatch '^[a-f0-9]{12}$'){throw 'Invalid operation identity.'}
$folder=Join-Path $env:ProgramData ('DoseWatchVmTools\Operations\'+$id)
$ancestor=$folder
while($ancestor -and $ancestor.Length -gt 3){
    if((Test-Path -LiteralPath $ancestor) -and ((Get-Item -LiteralPath $ancestor -Force).Attributes -band [IO.FileAttributes]::ReparsePoint)){throw 'Operation paths cannot traverse junctions.'}
    $ancestor=Split-Path -Parent $ancestor
}
New-Item -ItemType Directory -Path $folder -Force | Out-Null
$acl=Get-Acl -LiteralPath $folder;$acl.SetAccessRuleProtection($true,$false)
foreach($sidText in @('S-1-5-18','S-1-5-32-544')){
    $sid=[Security.Principal.SecurityIdentifier]::new($sidText)
    $acl.AddAccessRule([Security.AccessControl.FileSystemAccessRule]::new($sid,'FullControl','ContainerInherit,ObjectInherit','None','Allow'))
}
Set-Acl -LiteralPath $folder -AclObject $acl
$scriptPath=Join-Path $folder 'run.ps1'
$recordPath=Join-Path $folder 'owner.json'
$cancelPath=Join-Path $folder 'terminate.request'
$childConfig=$c | Select-Object * -ExcludeProperty password,runner_body
$encoded=[Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes(($childConfig | ConvertTo-Json -Depth 30 -Compress)))
$body=@"
`$ErrorActionPreference='Stop'
[Console]::OutputEncoding=[Text.UTF8Encoding]::new(`$false)
try {
    `$config=[Text.Encoding]::UTF8.GetString([Convert]::FromBase64String('$encoded')) | ConvertFrom-Json
    `$body=[ScriptBlock]::Create([Text.Encoding]::UTF8.GetString([Convert]::FromBase64String('$($c.runner_body)')))
    & `$body `$config '$op'
    exit 0
} catch { Write-Output ('Runner failed: '+`$_.Exception.Message); exit 1 }
"@
[IO.File]::WriteAllText($scriptPath,$body,[Text.UTF8Encoding]::new($false))
$start=[Diagnostics.ProcessStartInfo]::new()
$start.FileName=Join-Path $env:SystemRoot 'System32\WindowsPowerShell\v1.0\powershell.exe'
$start.Arguments='-NoProfile -NonInteractive -ExecutionPolicy Bypass -File "'+$scriptPath+'"'
$start.UseShellExecute=$false;$start.CreateNoWindow=$true
$start.RedirectStandardOutput=$true;$start.RedirectStandardError=$true
$process=$null
$record=@{id=$id;state='starting';step='connect';pid=0;started_ticks=0;exit_code=$null}
function Save-Owner {
    $temporary=$recordPath+'.tmp'
    [IO.File]::WriteAllText($temporary,($record | ConvertTo-Json -Compress),[Text.UTF8Encoding]::new($false))
    Move-Item -LiteralPath $temporary -Destination $recordPath -Force
}
try{
    if(Test-Path -LiteralPath $cancelPath){$record.state='cancelled';Save-Owner;throw 'Operation was terminated before it started.'}
    $process=[Diagnostics.Process]::Start($start)
    $record.pid=$process.Id;$record.started_ticks=$process.StartTime.ToUniversalTime().Ticks;$record.state='running';Save-Owner
    $errorRead=$process.StandardError.ReadToEndAsync()
    $read=$process.StandardOutput.ReadLineAsync()
    while($true){
        if($read -and $read.Wait(500)){
            $line=$read.GetAwaiter().GetResult()
            if($null -eq $line){$read=$null}else{
                if($line -match '\[DWSTEP:([a-z]+)\]'){$record.step=$Matches[1];Save-Owner}
                Write-Output $line
                $read=$process.StandardOutput.ReadLineAsync()
            }
        }
        if((Test-Path -LiteralPath $cancelPath) -and -not $process.HasExited){
            & taskkill.exe /PID $process.Id /T /F 2>&1 | Out-Null
            if(-not $process.WaitForExit(5000)){throw 'The operation process tree could not be terminated.'}
        }
        if(-not $read -and $process.WaitForExit(500)){break}
    }
    $process.WaitForExit()
    foreach($line in ($errorRead.GetAwaiter().GetResult() -split "`r?`n")){if($line){Write-Output $line}}
    $record.exit_code=$process.ExitCode
    $record.state=if(Test-Path -LiteralPath $cancelPath){'cancelled'}elseif($process.ExitCode -eq 0){'complete'}else{'failed'}
    Save-Owner
    if($record.state -eq 'cancelled'){Write-Output '[DWCANCELLED]';throw 'Operation terminated. Completed VM changes were not rolled back.'}
    if($process.ExitCode -ne 0){throw "Operation exited with code $($process.ExitCode)."}
}finally{
    if($record.state -eq 'running'){$record.state='unknown';Save-Owner}
    if(Test-Path -LiteralPath $scriptPath){Remove-Item -LiteralPath $scriptPath -Force -ErrorAction SilentlyContinue}
    if($process){$process.Dispose()}
}
