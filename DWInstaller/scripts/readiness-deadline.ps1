param($Config,[int]$LimitSeconds=300)
$ErrorActionPreference='Stop'
$LimitSeconds=[math]::Min(300,[math]::Max(1,$LimitSeconds))
$configText=[Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes(($Config | ConvertTo-Json -Depth 30 -Compress)))
$body="`$c=[Text.Encoding]::UTF8.GetString([Convert]::FromBase64String('$configText')) | ConvertFrom-Json`n& ([ScriptBlock]::Create([Text.Encoding]::UTF8.GetString([Convert]::FromBase64String('__READINESS_BODY__')))) `$c`n"
$psi=[Diagnostics.ProcessStartInfo]::new()
$psi.FileName=Join-Path $env:SystemRoot 'System32\WindowsPowerShell\v1.0\powershell.exe'
$psi.Arguments='-NoLogo -NoProfile -NonInteractive -ExecutionPolicy Bypass -Command -'
$psi.UseShellExecute=$false;$psi.CreateNoWindow=$true
$psi.RedirectStandardInput=$true;$psi.RedirectStandardOutput=$true;$psi.RedirectStandardError=$true
$process=[Diagnostics.Process]::new();$process.StartInfo=$psi
try{
    [void]$process.Start()
    $timer=[Diagnostics.Stopwatch]::StartNew()
    $errors=$process.StandardError.ReadToEndAsync()
    $process.StandardInput.WriteLine($body);$process.StandardInput.Close()
    $read=$process.StandardOutput.ReadLineAsync()
    while($true){
        if($timer.Elapsed.TotalSeconds -ge $LimitSeconds){
            if(-not $process.HasExited){& taskkill.exe /PID $process.Id /T /F 2>&1 | Out-Null}
            throw '[APPLICATION_NOT_READY] Readiness timed out after 5 minutes, including recovery. Inspect deployment/server.log and use Recovery or Resume; installation is not verified.'
        }
        if($read -and $read.Wait(100)){
            $line=$read.GetAwaiter().GetResult()
            if($null -eq $line){$read=$null}else{Write-Output $line;$read=$process.StandardOutput.ReadLineAsync()}
        }
        if(-not $read -and $process.HasExited){break}
        if(-not $read){Start-Sleep -Milliseconds 100}
    }
    if($process.ExitCode -ne 0 -or $errors.GetAwaiter().GetResult()){throw '[APPLICATION_NOT_READY] Application readiness failed. Inspect deployment/server.log and retry after remediation.'}
}finally{
    if(-not $process.HasExited){try{& taskkill.exe /PID $process.Id /T /F 2>&1 | Out-Null}catch{}}
    $body=$null;$configText=$null;$process.Dispose()
}

