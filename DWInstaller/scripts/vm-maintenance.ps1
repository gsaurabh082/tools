param($Config, [ValidateSet('tools','command')][string]$Operation)
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
Write-Output '[DWSTEP:prepare] Preparing VM action'

# Each process is hidden and awaited. Both streams drain asynchronously to avoid
# pipe deadlocks. Output is returned when the process finishes, with heartbeats meanwhile.
function Run-Bounded([string]$File, [string]$Arguments, [string]$Directory, [int]$Seconds) {
    $start = [Diagnostics.ProcessStartInfo]::new()
    $start.FileName = $File
    $start.Arguments = $Arguments
    $start.WorkingDirectory = $Directory
    $start.UseShellExecute = $false
    $start.CreateNoWindow = $true
    $start.RedirectStandardOutput = $true
    $start.RedirectStandardError = $true
    $process = [Diagnostics.Process]::new()
    $process.StartInfo = $start
    $started = $false
    try {
        if (-not $process.Start()) { throw 'Could not start the VM process.' }
        $started = $true
        $stdout = $process.StandardOutput.ReadToEndAsync()
        $stderr = $process.StandardError.ReadToEndAsync()
        $deadline = (Get-Date).AddSeconds($Seconds)
        $heartbeat = (Get-Date).AddSeconds(15)
        while (-not $process.WaitForExit(1000)) {
            if ((Get-Date) -ge $deadline) { throw "VM action timed out after $Seconds seconds. The runner is stopping its process tree." }
            if ((Get-Date) -ge $heartbeat) { Write-Output 'VM process is still running...'; $heartbeat = (Get-Date).AddSeconds(15) }
        }
        $code = $process.ExitCode
        foreach ($stream in @($stdout, $stderr)) {
            $text = $stream.GetAwaiter().GetResult()
            if ($text) { foreach ($line in ($text -split "`r?`n")) { if ($line) { Write-Output ("[output] " + $line.Replace('[DWSTEP:', '[text:').Replace('[DWVERSION]', '[version text]')) } } }
        }
        Write-Output "Process exit code: $code"
        # Return the exit code separately from pipeline output.
        $script:actionExitCode = $code
    } finally {
        if ($started -and -not $process.HasExited) {
            & "$env:SystemRoot\System32\taskkill.exe" /PID $process.Id /T /F 2>&1 | Out-Null
        }
        $process.Dispose()
    }
}

function Install-Standalone($Package,[string]$Key,[int]$Seconds) {
    if(-not $Package -or $Package.sha256 -notmatch '^[a-f0-9]{64}$' -or $Package.version -notmatch '^\d+(?:\.\d+){0,4}$'){throw 'A verified official installer manifest is unavailable.'}
    $uri=[uri]$Package.url
    $trusted=($Key -eq 'chrome' -and $uri.Host -eq 'dl.google.com') -or
        ($Key -eq 'heidisql' -and $uri.Host -eq 'github.com' -and $uri.AbsolutePath -like '/HeidiSQL/HeidiSQL/releases/download/*') -or
        ($Key -eq 'notepadpp' -and $uri.Host -eq 'github.com' -and $uri.AbsolutePath -like '/notepad-plus-plus/notepad-plus-plus/releases/download/*') -or
        ($Key -eq 'winrar' -and $uri.Host -eq 'www.rarlab.com' -and $uri.AbsolutePath -like '/rar/*')
    if($uri.Scheme -ne 'https' -or -not $trusted){throw 'The utility download is not on its allowlisted official origin.'}
    $folder=Join-Path $env:ProgramData ('DoseWatchVmTools\Installers\'+[guid]::NewGuid().ToString('N'))
    New-Item -ItemType Directory -Path $folder -Force | Out-Null
    $extension=if($Package.kind -eq 'msi'){'.msi'}else{'.exe'}
    $setup=Join-Path $folder ($Key+'-'+$Package.version+$extension)
    Write-Output "WinGet is unavailable; downloading official $($Package.id) $($Package.version)."
    [Net.ServicePointManager]::SecurityProtocol=[Net.SecurityProtocolType]::Tls12
    $started=Get-Date
    if($Package.staged_file){
        $transferRoot=[IO.Path]::GetFullPath((Join-Path $env:ProgramData 'DoseWatchVmTools\Transfers')).TrimEnd('\')+'\'
        $staged=[IO.Path]::GetFullPath([string]$Package.staged_file)
        if(-not $staged.StartsWith($transferRoot,[StringComparison]::OrdinalIgnoreCase) -or -not (Test-Path -LiteralPath $staged -PathType Leaf)){throw 'The verified transferred installer was not found in its staging directory.'}
        Copy-Item -LiteralPath $staged -Destination $setup -ErrorAction Stop
        Write-Output 'Using installer transferred through authenticated WinRM.'
    }else{Invoke-WebRequest -Uri $Package.url -OutFile $setup -UseBasicParsing -TimeoutSec ([math]::Min(300,$Seconds))}
    if((Get-FileHash -LiteralPath $setup -Algorithm SHA256).Hash -ine $Package.sha256){throw 'Installer SHA256 did not match the Microsoft WinGet manifest. Nothing was executed.'}
    $signature=Get-AuthenticodeSignature -LiteralPath $setup
    if($signature.Status -notin @('Valid','NotSigned')){throw "Installer signature validation failed: $($signature.Status)."}
    Write-Output "SHA256 verified; signature status: $($signature.Status)."
    $remaining=$Seconds-[int]((Get-Date)-$started).TotalSeconds
    if($remaining -lt 1){throw 'Utility download reached the action timeout.'}
    switch($Package.kind){
        'msi' {Run-Bounded "$env:SystemRoot\System32\msiexec.exe" ('/i "'+$setup+'" /qn /norestart /L*v "'+(Join-Path $folder 'installer.log')+'"') $folder $remaining}
        'inno' {Run-Bounded $setup '/VERYSILENT /SUPPRESSMSGBOXES /NORESTART /SP- /ALLUSERS' $folder $remaining}
        'nsis' {Run-Bounded $setup '/S' $folder $remaining}
        'winrar' {Run-Bounded $setup '-s1' $folder $remaining}
        default {throw 'Unsupported standalone installer type.'}
    }
    Write-Output "Official installer retained on VM: $setup"
    if($script:actionExitCode -eq 3010){Write-Output 'A reboot is required; use the coordinated reboot action.';$script:actionExitCode=0}
}

if ($Operation -eq 'tools') {
    $winget = Get-Command winget.exe -ErrorAction SilentlyContinue
    $packages = [ordered]@{chrome='Google.Chrome';heidisql='HeidiSQL.HeidiSQL';notepadpp='Notepad++.Notepad++';winrar='RARLab.WinRAR'}
    $deadline = (Get-Date).AddSeconds([int]$Config.timeout_seconds)
    $failed = @()
    foreach ($entry in $packages.GetEnumerator()) {
        Write-Output "[DWSTEP:$($entry.Key)] Processing $($entry.Value)"
        if ($entry.Key -notin @($Config.packages)) { Write-Output 'Not selected; skipped.'; continue }
        $remaining = [int][Math]::Floor(($deadline - (Get-Date)).TotalSeconds)
        if ($remaining -lt 1) { throw 'Tool installation reached its overall timeout.' }
        # Unknown installers and arbitrary package IDs are not accepted by this action.
        if($winget){Run-Bounded $winget.Source "install --exact --id $($entry.Value) --source winget --scope machine --silent --accept-source-agreements --accept-package-agreements --disable-interactivity" $env:TEMP $remaining}
        else{
            $manifest=if($Config.standalone_packages){$Config.standalone_packages.PSObject.Properties[$entry.Key].Value}else{$null}
            try{Install-Standalone $manifest $entry.Key $remaining}catch{$failed+=$entry.Value;Write-Output ('Package installation failed: '+$entry.Value+'; '+$_.Exception.Message);continue}
        }
        # WinGet reports already-current packages with APPINSTALLER_CLI_ERROR_UPDATE_NOT_APPLICABLE.
        if ($script:actionExitCode -eq -1978335189) { Write-Output 'Package is already installed and current.' }
        elseif ($script:actionExitCode -ne 0) { $failed += $entry.Value; Write-Output "Package installation failed: $($entry.Value)" }
    }
    Write-Output '[DWSTEP:report] Tool installation results'
    if ($failed.Count) { throw "Failed packages: $($failed -join ', '). Review each package output above." }
    Write-Output 'All selected tools installed or already current.'
    return
}

$folder = [IO.Path]::GetFullPath([string]$Config.working_directory)
if (-not (Test-Path -LiteralPath $folder -PathType Container)) { throw 'The command working directory does not exist on this VM.' }
$encodedText = [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes([string]$Config.command))
$body = @"
`$ErrorActionPreference = 'Stop'
`$ProgressPreference = 'SilentlyContinue'
`$global:LASTEXITCODE = 0
`$commandText = [Text.Encoding]::UTF8.GetString([Convert]::FromBase64String('$encodedText'))
try {
    if ('$($Config.shell)' -eq 'cmd') { & `$env:ComSpec /d /s /c `$commandText }
    else { & ([ScriptBlock]::Create(`$commandText)) }
    if (-not `$?) { exit 1 }
    exit `$global:LASTEXITCODE
} catch { [Console]::Error.WriteLine(`$_.Exception.Message); exit 1 }
"@
Write-Output '[DWSTEP:execute] Running command; output is returned when it exits'
$ps = Join-Path $env:SystemRoot 'System32\WindowsPowerShell\v1.0\powershell.exe'
$commandFile=Join-Path $env:TEMP ('DWCommand-'+[guid]::NewGuid().ToString('N')+'.ps1')
try{
    # An encoded command expands input several times and exceeds Windows' process
    # command-line limit for otherwise valid scripts. Use a private, temporary file.
    [IO.File]::WriteAllText($commandFile,$body,[Text.UTF8Encoding]::new($false))
    $acl=Get-Acl -LiteralPath $commandFile
    $acl.SetAccessRuleProtection($true,$false)
    foreach($sidText in @('S-1-5-18','S-1-5-32-544',[Security.Principal.WindowsIdentity]::GetCurrent().User.Value)){
        $sid=[Security.Principal.SecurityIdentifier]::new($sidText)
        $acl.AddAccessRule([Security.AccessControl.FileSystemAccessRule]::new($sid,'FullControl','Allow'))
    }
    Set-Acl -LiteralPath $commandFile -AclObject $acl
    Run-Bounded $ps ('-NoProfile -NonInteractive -ExecutionPolicy Bypass -OutputFormat Text -File "'+$commandFile+'"') $folder ([int]$Config.timeout_seconds)
}finally{
    if(Test-Path -LiteralPath $commandFile){Remove-Item -LiteralPath $commandFile -Force -ErrorAction SilentlyContinue}
}
Write-Output '[DWSTEP:report] Command output collected'
if ($script:actionExitCode -ne 0) { throw "Command exited with code $script:actionExitCode." }
Write-Output 'Command completed successfully.'
