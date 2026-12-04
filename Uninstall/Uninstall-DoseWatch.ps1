# DoseWatch cleanup helper for Windows installations and Windows VMs.
# It does not remove a VM or hypervisor. It only targets the DoseWatch product.

$ErrorActionPreference = 'Continue'
$knownServiceNames = @('WildFlyDW', 'GE_DoseWatch', 'DWWildfly')
$candidateRoots = New-Object System.Collections.Generic.List[string]

function Add-InstallRoot {
    param([string]$Path)
    if ([string]::IsNullOrWhiteSpace($Path)) { return }
    try {
        $full = [System.IO.Path]::GetFullPath([Environment]::ExpandEnvironmentVariables($Path.Trim().Trim('"'))).TrimEnd('\')
        # Only accept a recognizable DoseWatch installation tree. This prevents
        # accidental deletion of a broad parent such as Program Files.
        $marker = Join-Path $full 'servers\DWWildFly'
        $driveRoot = [System.IO.Path]::GetPathRoot($full).TrimEnd('\')
        if ($full -ne $driveRoot -and (Test-Path -LiteralPath $marker -PathType Container) -and -not $candidateRoots.Contains($full)) {
            $candidateRoots.Add($full)
        }
    } catch { }
}

function Get-DoseWatchUninstallEntries {
    $locations = @(
        'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\*',
        'HKLM:\SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall\*',
        'HKCU:\SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\*'
    )
    foreach ($location in $locations) {
        Get-ItemProperty -Path $location -ErrorAction SilentlyContinue |
            Where-Object { $_.DisplayName -and $_.DisplayName -match '(?i)DoseWatch|SerphyDose' }
    }
}

function Start-RegisteredUninstaller {
    param($Entry)
    $command = [string]$Entry.UninstallString
    if ([string]::IsNullOrWhiteSpace($command)) { $command = [string]$Entry.QuietUninstallString }
    if ([string]::IsNullOrWhiteSpace($command)) {
        Write-Warning "No uninstall command is registered for '$($Entry.DisplayName)'."
        return
    }

    Write-Host "`nLaunching registered uninstaller: $($Entry.DisplayName)" -ForegroundColor Cyan
    Write-Host 'Complete its prompts. The cleanup will continue after it exits.'
    # Registry uninstall commands commonly contain an executable plus arguments.
    # Run them through cmd.exe to preserve the vendor-provided command line.
    $process = Start-Process -FilePath $env:ComSpec -ArgumentList @('/d', '/s', '/c', ('"' + $command + '"')) -PassThru
    $process.WaitForExit()
    Write-Host "Uninstaller exited with code $($process.ExitCode)."
}

Write-Host 'DoseWatch cleanup tool' -ForegroundColor Cyan
Write-Host 'This removes the DoseWatch application from this Windows machine or VM.'
Write-Host 'It does not delete the VM, Windows, VirtualBox, Hyper-V, shared database services, or DataLink.'

$entries = @(Get-DoseWatchUninstallEntries | Sort-Object DisplayName, PSPath -Unique)
foreach ($entry in $entries) {
    Add-InstallRoot -Path ([string]$entry.InstallLocation)
}

$services = @(Get-CimInstance Win32_Service -ErrorAction SilentlyContinue | Where-Object { $knownServiceNames -contains $_.Name })
foreach ($service in $services) {
    # The service executable is often under <install>\servers\DWWildFly\bin.
    $path = [string]$service.PathName
    if ($path -match '(?i)^(?<root>.*?)[\\/]servers[\\/]DWWildFly[\\/]') {
        Add-InstallRoot -Path $Matches.root.Trim().Trim('"')
    }
}

if ($entries.Count -eq 0 -and $services.Count -eq 0) {
    Write-Host "`nNo DoseWatch uninstall entry or known DoseWatch service was found." -ForegroundColor Yellow
} else {
    Write-Host "`nFound $($entries.Count) DoseWatch uninstall entry/entries and $($services.Count) known DoseWatch service(s)."
    foreach ($service in $services) { Write-Host "  Service: $($service.Name) [$($service.State)]" }
    foreach ($entry in $entries) { Write-Host "  Product: $($entry.DisplayName)" }

    $proceed = Read-Host "`nType UNINSTALL to run the registered DoseWatch uninstaller(s) and remove remaining DoseWatch services"
    if ($proceed -cne 'UNINSTALL') {
        Write-Host 'Cancelled. No changes were made.' -ForegroundColor Yellow
        exit 0
    }

    foreach ($entry in $entries) { Start-RegisteredUninstaller -Entry $entry }

    # The vendor uninstaller may already have removed these services. Remove only
    # the exact legacy/current DoseWatch service names documented in the installer.
    foreach ($name in $knownServiceNames) {
        $service = Get-Service -Name $name -ErrorAction SilentlyContinue
        if ($service) {
            Write-Host "Removing leftover DoseWatch service '$name'..."
            if ($service.Status -ne 'Stopped') {
                Stop-Service -Name $name -Force -ErrorAction SilentlyContinue
                $service.WaitForStatus('Stopped', [TimeSpan]::FromSeconds(20))
            }
            & sc.exe delete $name | Out-Host
        }
    }

    if ($candidateRoots.Count -gt 0) {
        Write-Host "`nRecognized DoseWatch installation folder(s):" -ForegroundColor Yellow
        foreach ($root in $candidateRoots) { Write-Host "  $root" }
        Write-Host 'Deleting a folder removes all application files and local data stored inside it.' -ForegroundColor Yellow
        $purge = Read-Host "To permanently delete these exact folder(s), type DELETE FOLDERS"
        if ($purge -ceq 'DELETE FOLDERS') {
            foreach ($root in $candidateRoots) {
                # Revalidate immediately before recursive deletion.
                $marker = Join-Path $root 'servers\DWWildFly'
                $driveRoot = [System.IO.Path]::GetPathRoot($root).TrimEnd('\')
                if ($root -ne $driveRoot -and (Test-Path -LiteralPath $marker -PathType Container)) {
                    Remove-Item -LiteralPath $root -Recurse -Force -ErrorAction Continue
                    Write-Host "Removed: $root"
                } else {
                    Write-Warning "Skipped $root because it no longer passes the DoseWatch folder safety check."
                }
            }
        } else {
            Write-Host 'Kept the listed folder(s). Use the product uninstaller or remove them manually after review.' -ForegroundColor Yellow
        }
    } else {
        Write-Host "`nNo recognized DoseWatch installation root was found; no folders will be recursively deleted." -ForegroundColor Yellow
    }
}

Write-Host "`nCleanup run complete. Review any warnings above; a restart may be needed if files were locked." -ForegroundColor Green
