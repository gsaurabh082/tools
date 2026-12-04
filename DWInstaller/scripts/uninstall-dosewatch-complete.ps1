# Configured from the user's uninstall-dosewatch-complete.ps1.
# Invoked inside the target VM by the local deployment workspace, or run locally as Administrator.
[CmdletBinding()]
param(
    [string]$InstallRoot = 'C:\SerphyDose',
    [string]$UninstallerPath = '',
    [ValidateSet('Preserve','Delete')][string]$DataDisposition = 'Preserve',
    [string[]]$PreservePaths = @(),
    [string[]]$ExternalDataPaths = @(),
    [switch]$RemoveDatabaseComponents,
    [switch]$RemoveLegacyComponents,
    [switch]$RemoveEnvironmentVariables,
    [switch]$PlanOnly,
    [string]$Confirmation = ''
)
$ErrorActionPreference = 'Stop'

function Full-Path([string]$Value) {
    if ($Value -notmatch '^[A-Za-z]:[\\/]' -or $Value -match '[\x00-\x1f<>"|?*]') { throw 'Use an absolute local Windows path.' }
    return [IO.Path]::GetFullPath($Value.Replace('/', '\')).TrimEnd('\')
}
function Assert-OrdinaryPath([string]$Value) {
    $full = Full-Path $Value
    $blocked = @('Windows','Program Files','Program Files (x86)','ProgramData','Users','Documents and Settings','$Recycle.Bin','System Volume Information')
    if ($full.Length -le 3 -or ($full.Substring(3) -in $blocked)) { throw "Refusing protected cleanup path: $full" }
    if ($full -match '^[A-Za-z]:\\Windows(?:\\|$)') { throw 'Windows directories cannot be removed.' }
    $cursor = $full
    while ($cursor -and $cursor.Length -gt 3) {
        if (Test-Path -LiteralPath $cursor) {
            $item = Get-Item -LiteralPath $cursor -Force
            if ($item.Attributes -band [IO.FileAttributes]::ReparsePoint) { throw "Refusing junction or symbolic-link path: $cursor" }
        }
        $cursor = Split-Path -Parent $cursor
    }
    return $full
}
function Within([string]$Child, [string]$Parent) {
    return $Child.Equals($Parent, [StringComparison]::OrdinalIgnoreCase) -or $Child.StartsWith($Parent + '\', [StringComparison]::OrdinalIgnoreCase)
}
# A step that fails for a genuine reason (component absent in this version, already removed, locked) is reported
# and skipped so the remaining cleanup still runs. Safety checks and restore conflicts are NOT wrapped in this.
$warnList = [System.Collections.ArrayList]::new()
function Invoke-Optional([string]$What, [scriptblock]$Action) {
    try { & $Action }
    catch {
        $msg = ($_.Exception.Message -replace '\s+', ' ')
        [void]$warnList.Add("$What : $msg")
        Write-Output "[WARN] Skipped: $What - $msg"
    }
}
function Remove-ApprovedFolder([string]$Value) {
    $full = Assert-OrdinaryPath $Value
    if (Test-Path -LiteralPath $full) {
        # Junctions/symlinks inside the tree must never be followed. Remove the link entries themselves (the target stays
        # untouched), deepest first, then the real tree. rmdir on a link removes only the link and refuses a real directory.
        $links = @(Get-ChildItem -LiteralPath $full -Recurse -Force -Attributes ReparsePoint -ErrorAction Stop)
        foreach ($link in ($links | Sort-Object { $_.FullName.Length } -Descending)) {
            Write-Output "Removing link entry (its target is left untouched): $($link.FullName)"
            if ($link.PSIsContainer) { & cmd.exe /c ('rmdir "' + $link.FullName + '"') 2>&1 | Out-Null }
            else { Remove-Item -LiteralPath $link.FullName -Force -ErrorAction Stop }
        }
        $stillLinked = @(Get-ChildItem -LiteralPath $full -Recurse -Force -Attributes ReparsePoint -ErrorAction SilentlyContinue)
        if ($stillLinked.Count) { throw "Could not remove $($stillLinked.Count) link entr(ies) inside $full; review manually." }
        Write-Output "Removing approved folder: $full"
        try { Remove-Item -LiteralPath $full -Recurse -Force -ErrorAction Stop }
        catch {
            # Deeply nested Java trees can exceed MAX_PATH; rd with the \\?\ prefix handles long paths.
            # The path was validated above (ordinary folder) and its link entries were removed without following them.
            Write-Output "Remove-Item could not delete everything ($($_.Exception.Message -replace '\s+', ' ')); retrying with long-path removal."
            & cmd.exe /c ('rd /s /q "\\?\' + $full + '"') 2>&1 | Out-Null
            if (Test-Path -LiteralPath $full) { throw "Folder still exists after long-path removal: $full" }
        }
    }
}
function Run-Program([string]$Executable, [string]$Arguments, [int[]]$Accepted = @(0)) {
    $p = Start-Process -FilePath $Executable -ArgumentList $Arguments -Wait -PassThru -WindowStyle Hidden
    if ($p.ExitCode -notin $Accepted) {
        # Surface the vendor's own log so the reason for the failure is visible in the tool.
        try {
            $logs = @(Get-ChildItem -Path $env:TEMP, (Join-Path $env:SystemRoot 'Temp') -Filter 'i4j_log*' -File -ErrorAction SilentlyContinue |
                Sort-Object LastWriteTime -Descending | Select-Object -First 2)
            foreach ($log in $logs) {
                Write-Output "--- vendor log tail: $($log.FullName)"
                Get-Content -LiteralPath $log.FullName -Tail 40 -ErrorAction SilentlyContinue | ForEach-Object { Write-Output ('    ' + $_) }
            }
            if (-not $logs) { Write-Output 'No vendor i4j_log file was found in the temp folders.' }
            Write-Output "--- vendor command: $Executable $Arguments"
            $i4j = Join-Path (Split-Path -Parent $Executable) '.install4j'
            if (Test-Path -LiteralPath $i4j) {
                Write-Output "--- contents of ${i4j}:"
                Get-ChildItem -LiteralPath $i4j -ErrorAction SilentlyContinue | Select-Object -First 25 | ForEach-Object { Write-Output ('    ' + $_.Name + '  ' + $_.Length + ' bytes  ' + $_.LastWriteTime) }
                foreach ($log in @(Get-ChildItem -LiteralPath $i4j -Filter '*.log' -File -ErrorAction SilentlyContinue | Sort-Object LastWriteTime -Descending | Select-Object -First 1)) {
                    Write-Output "--- tail of $($log.FullName)"
                    Get-Content -LiteralPath $log.FullName -Tail 30 -ErrorAction SilentlyContinue | ForEach-Object { Write-Output ('    ' + $_) }
                }
            } else { Write-Output "No .install4j folder beside the vendor uninstaller ($i4j)." }
            $argFile = [regex]::Match($Arguments, '-varfile "([^"]+)"').Groups[1].Value
            if ($argFile -and (Test-Path -LiteralPath $argFile)) {
                Write-Output "--- response file passed to the vendor ($argFile):"
                Get-Content -LiteralPath $argFile | ForEach-Object { Write-Output ('    ' + $_) }
            }
        } catch { Write-Output 'Could not read the vendor log.' }
        throw "Component removal failed with exit code $($p.ExitCode). Remaining cleanup stopped." }
    if ($p.ExitCode -eq 3010) { Write-Output 'Component removal requires a reboot; no reboot was initiated.' }
}

$root = Assert-OrdinaryPath $InstallRoot
if ($root -notmatch '^[A-Za-z]:\\SerphyDose$') { throw 'Install root must be a top-level SerphyDose directory.' }
if (-not $PlanOnly -and $Confirmation -cne 'UNINSTALL') { throw 'Supply -Confirmation UNINSTALL before executing removal.' }
if ($ExternalDataPaths.Count -gt 0 -and $DataDisposition -ne 'Delete') { throw 'External folder removal requires Delete mode.' }
if ($RemoveLegacyComponents -and -not $RemoveDatabaseComponents) { throw 'Legacy component removal also requires database-component removal.' }

Write-Output '[DWSTEP:locate] Reading saved installation configuration'
# Snapshot response settings before the vendor removes .install4j and SerphyDose.
$settings = @{}
$response = Join-Path $root '.install4j\response.varfile'
if (Test-Path -LiteralPath $response) {
    foreach ($line in (Get-Content -LiteralPath $response)) {
        if ($line -match '^\s*([^#!][^=]*?)\s*=\s*(.*)$') {
            $settings[$Matches[1].Trim()] = $Matches[2].Trim().Replace('\\', '\').Replace('\:', ':')
        }
    }
}
$drive = [IO.Path]::GetPathRoot($root).TrimEnd('\')
$baoDrive = if ($settings['openbao.install.location']) { $settings['openbao.install.location'] } else { $drive }
if ($baoDrive -notmatch '^[A-Za-z]:$') { throw 'OpenBao installation location must be a drive letter such as C:.' }
$baoRoot = Assert-OrdinaryPath (Join-Path ($baoDrive + '\') 'GE_Install\OpenBao')
$sslRoot = Assert-OrdinaryPath (Join-Path ($baoDrive + '\') 'GE_Install\OpenSSL')
$external = @($ExternalDataPaths | ForEach-Object { Assert-OrdinaryPath $_ } | Sort-Object -Unique)
foreach ($path in $external) {
    if ((Within $root $path) -or (Within $path $root)) { throw 'Additional cleanup folders must be separate from the install root.' }
}
if (-not $PreservePaths.Count) { $PreservePaths = @((Join-Path $root 'data'), (Join-Path $root 'secrets.json')) }
$retained = @($PreservePaths | ForEach-Object { Assert-OrdinaryPath $_ } | Sort-Object -Unique)
foreach ($path in $retained) {
    if ($path -eq $root -or -not (Within $path $root)) { throw 'Retained paths must be strictly inside the install root.' }
    if ($path -eq (Join-Path $root '.install4j') -or (Within $path (Join-Path $root '.install4j'))) { throw 'The installer metadata directory cannot be moved before uninstall.' }
    foreach ($other in $retained) { if ($path -ne $other -and (Within $other $path)) { throw 'Retained paths must not be nested.' } }
}
if ($UninstallerPath) { $vendor = Assert-OrdinaryPath $UninstallerPath }
else { $vendor = Join-Path $root 'uninstall.exe' }
if (-not (Within $vendor $root) -or [IO.Path]::GetExtension($vendor) -ine '.exe') { throw 'Vendor uninstaller must be an executable inside the install root.' }
foreach ($path in $retained) { if (Within $vendor $path) { throw 'A retained path cannot contain the vendor uninstaller.' } }
if ($PlanOnly) {
    Write-Output "PLAN ONLY - no changes: root=$root; disposition=$DataDisposition"
    Write-Output "OpenBao supplemental configuration uses $baoRoot"
    Write-Output "Database components: $([bool]$RemoveDatabaseComponents); legacy MSI packages: $([bool]$RemoveLegacyComponents); product environment cleanup: $([bool]$RemoveEnvironmentVariables)"
    foreach ($path in $external) { Write-Output "Approved additional deletion: $path" }
    return
}
$principal = [Security.Principal.WindowsPrincipal]::new([Security.Principal.WindowsIdentity]::GetCurrent())
if (-not $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) { throw 'Run as Administrator on the DoseWatch VM.' }
if (-not (Test-Path -LiteralPath $vendor -PathType Leaf)) { Write-Output "[WARN] Vendor uninstaller not found: $vendor. It will be skipped; manual cleanup continues." }

# Identify specific candidate services from the supplied script. Generic database
# services additionally require the explicit database-components option.
$names = @('WildFlySL','WildFlyDW','GE_DataLink_Dicom_Listener_1','GE_DataLink_Dicom_Listener_2','GE_DataLink_Dicom_Listener_3',
    'GE_DataLink_Stow_Listener_1','GE_DataLink_Message_Broker','DW Monitoring','GE_SkinDoseMap_UI','GE_ADVANCED_LOGS',
    'GE_DataLink','GE_DoseWatch','GE_DMS','GE_ESB','GE Monitoring - Collector','GE Monitoring - Prometheus',
    'GE_DataLink_Pixel_Data_Dicom_Listener','GE_DW_OpenBao','GE_Manual_Entry','GE_ObjectiveIQ',
    'GE_RabbitMQ_Broker','GE_Media_Access','GE_Media_Management')
if ($RemoveDatabaseComponents) { $names += @('mysql56','MariaDB','GE Dose DB') }
$services = @(Get-CimInstance Win32_Service | Where-Object { $_.Name -in $names })
$uninstallKeys = @('HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\*','HKLM:\SOFTWARE\Wow6432Node\Microsoft\Windows\CurrentVersion\Uninstall\*')
$installedMsi = @(Get-ItemProperty -Path $uninstallKeys -ErrorAction SilentlyContinue)
$recovery = Join-Path $env:TEMP ('DWUninstall-' + [guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $recovery | Out-Null
Write-Output ('[DWRECOVERY]'+$recovery)
$supplemental = Join-Path $recovery 'openbao-uninstall.varfile'
$held = @()
try {
    Write-Output '[DWSTEP:stop] Stopping DoseWatch services'
    $visitedServices = @{}
    function Stop-ProductService([string]$Name) {
        if ($visitedServices[$Name]) { return }
        $visitedServices[$Name] = $true
        $state = Get-Service -Name $Name -ErrorAction SilentlyContinue
        if (-not $state -or $state.Status -eq 'Stopped') { return }
        foreach ($dependent in @($state.DependentServices | Where-Object { $_.Status -ne 'Stopped' })) {
            if ($dependent.Name -notin $names) { throw "Service $Name has an unrelated running dependent ($($dependent.Name)); review it before retrying." }
            Stop-ProductService $dependent.Name
        }
        # Stop-Service without -NoWait blocks forever on a service that ignores the stop request.
        Stop-Service -Name $Name -NoWait -ErrorAction SilentlyContinue
        try {
            (Get-Service -Name $Name).WaitForStatus('Stopped', [TimeSpan]::FromSeconds(45))
        } catch [System.ServiceProcess.TimeoutException] {
            # Escalate: end the service's own process. Never a shared host (svchost) and never PID 0.
            $svc = Get-CimInstance Win32_Service -Filter ("Name='" + $Name.Replace("'", "''") + "'")
            $procId = if ($svc) { [int]$svc.ProcessId } else { 0 }
            $proc = if ($procId -gt 0) { Get-CimInstance Win32_Process -Filter "ProcessId=$procId" } else { $null }
            if (-not $proc -or $proc.Name -ieq 'svchost.exe') { throw "Service $Name did not stop within 45 seconds and has no dedicated process to end." }
            Write-Output "Service $Name did not stop within 45 seconds; ending its process $($proc.Name) (PID $procId)."
            Stop-Process -Id $procId -Force -ErrorAction Stop
            (Get-Service -Name $Name).WaitForStatus('Stopped', [TimeSpan]::FromSeconds(30))
        }
    }
    foreach ($service in $services) {
        Write-Output "Stopping service: $($service.Name)"
        Invoke-Optional "stop service $($service.Name)" { Stop-ProductService $service.Name }
    }
    # The source killed every java.exe. Restrict this to processes whose executable
    # is actually inside the selected product root.
    foreach ($process in @(Get-CimInstance Win32_Process -Filter "Name='java.exe'")) {
        if ($process.ExecutablePath -and (Within (Full-Path $process.ExecutablePath) $root)) {
            Invoke-Optional "end Java process $($process.ProcessId)" { Stop-Process -Id $process.ProcessId -Force -ErrorAction Stop }
        }
    }
    Write-Output '[DWSTEP:preserve] Preparing data retention'
    if ($DataDisposition -eq 'Preserve') {
        foreach ($path in $retained) {
            if (Test-Path -LiteralPath $path) {
                $destination = Join-Path $recovery ('retained\' + $path.Substring($root.Length).TrimStart('\'))
                New-Item -ItemType Directory -Path (Split-Path -Parent $destination) -Force | Out-Null
                Move-Item -LiteralPath $path -Destination $destination
                $held += [pscustomobject]@{ Original = $path; Held = $destination }
            }
        }
    }
    # OpenBao ships only with newer versions (not 3.4.3). Supply the OpenBao response-file fix only when it is present.
    $hasOpenBao = ($settings.Keys | Where-Object { $_ -like 'openbao.*' }) -or (Test-Path -LiteralPath $baoRoot)
    $vendorArgs = '-q'
    if ($hasOpenBao) {
        # Forward slashes avoid Java .properties escape interpretation.
        $bao = $baoRoot.Replace('\','/')
        @("openbao.config.folder=$bao/config", "openbao.service.folder=$bao/service", "openbao.tls.folder=$bao/config/tls", "openbao.openssl.folder=$($sslRoot.Replace('\','/'))") |
            Set-Content -LiteralPath $supplemental -Encoding ASCII
        $vendorArgs = '-q -varfile "' + $supplemental + '"'
        Write-Output '[DWSTEP:vendor] Running quiet vendor uninstaller with OpenBao response-file fix'
    } else {
        Write-Output '[DWSTEP:vendor] Running quiet vendor uninstaller (OpenBao not present in this version; no OpenBao fix needed)'
    }
    if (-not (Test-Path -LiteralPath $vendor -PathType Leaf) -or -not (Test-Path -LiteralPath (Join-Path (Split-Path -Parent $vendor) '.install4j\files.log') -PathType Leaf)) {
        $why = 'the vendor uninstaller or .install4j/files.log is missing (an earlier removal was probably partial)'
        [void]$warnList.Add("vendor uninstall : $why")
        Write-Output "[WARN] Skipped: vendor uninstall - $why. Continuing with component, environment and folder cleanup."
    } else {
        Invoke-Optional 'vendor uninstall' { Run-Program $vendor $vendorArgs @(0,3010) }
    }

    Write-Output '[DWSTEP:components] Removing selected components and service remnants'
    if ($RemoveDatabaseComponents) {
        $databaseEntries = @($installedMsi | Where-Object { $_.DisplayName -match '^MariaDB\s+10\.11(?:\D|$)' })
        foreach ($entry in $databaseEntries) {
            $product = $null
            if ($entry.UninstallString -match '\{[0-9A-Fa-f-]{36}\}') { $product = $Matches[0] }
            elseif ($entry.PSChildName -match '^\{[0-9A-Fa-f-]{36}\}$') { $product = $entry.PSChildName }
            Write-Output "Removing installed component: $($entry.DisplayName)"
            if (-not $product) { [void]$warnList.Add("remove $($entry.DisplayName) : MSI product code could not be resolved"); Write-Output "[WARN] Skipped: remove $($entry.DisplayName) - MSI product code could not be resolved."; continue }
            Invoke-Optional "remove $($entry.DisplayName)" { Run-Program 'msiexec.exe' "/x $product /quiet /norestart" @(0,1605,1614,3010) }
        }
    }
    if ($RemoveLegacyComponents) {
        # Explicit product allowlist from the supplied uninstall script.
        $legacyCodes = @('3C0783C8-5E61-49E9-BBB2-6A849AFB563B','C33EA54A-B3BA-4816-91AD-64A49BD6BBCB','304ACA65-91F1-47C4-932E-EE101113BEEF',
            '38090087-14BB-4903-BAEB-AFAFC356D884','65404775-4945-405A-A8B5-949D44324416','F4F32820-641A-4D48-ACCE-CD7CDDA09B68',
            '26A24AE4-039D-4CA4-87B4-2F86418025F0','64A3A4F4-B792-11D6-A78A-00B0D0180250','26A24AE4-039D-4CA4-87B4-2F64180131F0',
            '64A3A4F4-B792-11D6-A78A-00B0D0180131','4A03706F-666A-4037-7777-5F2748764D10')
        foreach ($code in $legacyCodes) {
            if ($installedMsi | Where-Object { $_.PSChildName -eq "{$code}" }) {
                Write-Output "Removing selected legacy MSI {$code}"
                Invoke-Optional "remove legacy MSI {$code}" { Run-Program 'msiexec.exe' "/x {$code} /quiet /norestart" @(0,1605,1614,3010) }
            }
        }
    }
    if ($RemoveDatabaseComponents) {
        # An incomplete earlier install leaves a lone my.ini here, which makes the next MariaDB MSI refuse the folder.
        $mariaFolder = 'C:\Program Files\MariaDB 10.11'
        if ((Test-Path -LiteralPath $mariaFolder) -and -not (Test-Path -LiteralPath (Join-Path $mariaFolder 'bin\mysqld.exe'))) {
            Invoke-Optional 'remove leftover MariaDB folder' { Write-Output "Removing leftover MariaDB folder: $mariaFolder"; Remove-Item -LiteralPath $mariaFolder -Recurse -Force -ErrorAction Stop }
        }
    }
    foreach ($service in $services) {
        if (Get-Service -Name $service.Name -ErrorAction SilentlyContinue) {
            Invoke-Optional "delete service $($service.Name)" {
                & sc.exe delete $service.Name | Out-Null
                if ($LASTEXITCODE -notin @(0,1060,1072)) { throw "sc.exe delete returned $LASTEXITCODE." }
            }
        }
        # Delete only the selected service's Procrun/ErlSrv entry, never the parent tree.
        foreach ($parent in @('HKLM:\SOFTWARE\Wow6432Node\Apache Software Foundation\Procrun 2.0','HKLM:\SOFTWARE\Apache Software Foundation\Procrun 2.0','HKLM:\SOFTWARE\Ericsson\Erlang\ErlSrv\1.1')) {
            $key = Join-Path $parent $service.Name
            if (Test-Path -LiteralPath $key) { Invoke-Optional "remove registry key $key" { Remove-Item -LiteralPath $key -Recurse -Force } }
        }
    }
    $scheduled = Get-ScheduledTask -TaskName 'DoseWatch (WildFly) after power off recovery' -ErrorAction SilentlyContinue
    if ($scheduled) { Invoke-Optional 'remove recovery scheduled task' { Unregister-ScheduledTask -InputObject $scheduled -Confirm:$false } }

    Write-Output '[DWSTEP:environment] Processing selected machine environment cleanup'
    if ($RemoveEnvironmentVariables) {
        $variables = @('DW_ERLANG_HOME','ESB_HOST','ESB_PORT','OBSERVABILITY_LOCATION','GE_DOSEVAULT_TRUSTSTORE_PASSWORD','GE_BAO_STATIC_KEY',
            'GE_BAO_ROOT_TOKEN','GE_DW_SERIAL_NUMBER','GE_DW_SYSTEM_ID','GE_JMS_LOCAL_REPOSITORY','GE_SERVICES_FOLDER','GE_TESSERACT','GE_OPEN_BAO_CONNECTION_URL')
        $variables += @([Environment]::GetEnvironmentVariables('Machine').Keys | Where-Object { $_ -match '^GE_BAO_.*_SECRET_ID$|^GE_BAO_RECOVERY_KEY_\d+$' })
        foreach ($name in ($variables | Sort-Object -Unique)) {
            Invoke-Optional "remove environment variable $name" {
                [Environment]::SetEnvironmentVariable($name, $null, 'Machine')
                Write-Output "Removed product environment variable: $name"
            }
        }
        $javaHome = [Environment]::GetEnvironmentVariable('JAVA_HOME','Machine')
        if ($javaHome -and (Within (Full-Path $javaHome) $root)) { Invoke-Optional 'remove JAVA_HOME' { [Environment]::SetEnvironmentVariable('JAVA_HOME',$null,'Machine') } }
        $machinePath = [Environment]::GetEnvironmentVariable('PATH','Machine')
        if ($machinePath) {
            $remaining = @($machinePath -split ';' | Where-Object {
                $candidate = $_.Trim().Trim('"')
                -not ($candidate -match '^[A-Za-z]:[\\/]' -and (Within (Full-Path $candidate) $root))
            }) -join ';'
            if ($remaining -ne $machinePath) { [Environment]::SetEnvironmentVariable('PATH',$remaining,'Machine') }
        }
    }
    Write-Output '[DWSTEP:restore] Removing app files and restoring selected retained data'
    Invoke-Optional "remove folder $root" { Remove-ApprovedFolder $root }
    if ($DataDisposition -eq 'Delete') { foreach ($path in $external) { Invoke-Optional "remove folder $path" { Remove-ApprovedFolder $path } } }
    foreach ($item in $held) {
        if (Test-Path -LiteralPath $item.Held) {
            if (Test-Path -LiteralPath $item.Original) { throw "Restore conflict. Retained files remain in $recovery" }
            New-Item -ItemType Directory -Path (Split-Path -Parent $item.Original) -Force | Out-Null
            Move-Item -LiteralPath $item.Held -Destination $item.Original
        }
    }
    Write-Output '[DWSTEP:cleanup] Finalizing uninstall cleanup'
    if ($warnList.Count) {
        Write-Output "Configured DoseWatch uninstall finished with $($warnList.Count) skipped step(s):"
        foreach ($w in $warnList) { Write-Output "  - $w" }
        Write-Output 'Review the skipped steps; the tool then verifies what is actually left on the VM.'
    }
    Write-Output 'Configured DoseWatch uninstall completed. External folders were only removed when explicitly listed in Delete mode.'
} finally {
    # Preserve all recovery files if any restore failed. Never overwrite an existing destination.
    foreach ($item in $held) {
        if ((Test-Path -LiteralPath $item.Held) -and -not (Test-Path -LiteralPath $item.Original)) {
            try {
                New-Item -ItemType Directory -Path (Split-Path -Parent $item.Original) -Force | Out-Null
                Move-Item -LiteralPath $item.Held -Destination $item.Original
            } catch { Write-Warning "Data recovery required from $recovery" }
        }
    }
    $pending = @($held | Where-Object { Test-Path -LiteralPath $_.Held })
    if ($pending.Count) { Write-Warning "Retained files remain at $recovery. Recovery directory was kept." }
    else { Remove-Item -LiteralPath $recovery -Recurse -Force }
}
