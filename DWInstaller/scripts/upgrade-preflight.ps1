param($Config,[switch]$ValidateTarget)
$ErrorActionPreference='Stop'
$root=[IO.Path]::GetFullPath([string]$Config.install_root).TrimEnd('\')
if(-not(Test-Path -LiteralPath (Join-Path $root '.install4j\files.log') -PathType Leaf)){throw '[UPGRADE_NOT_INSTALLED] No completed vendor installation was found at the selected root.'}
$role=if($Config.role){[string]$Config.role}else{'single'}
$ear=if($role -like 'link-*'){'servers\SLWildFly\standalone\deployments\SerphyLink.ear'}else{'servers\DWWildFly\standalone\deployments\SerphyDose.ear'}
$archivePath=Join-Path $root $ear
$version=$null;$source=$null;$applicationRelease=$null
$parameters=Join-Path $root '.install4j\i4jparams.conf'
if((Test-Path -LiteralPath $parameters -PathType Leaf) -and (Get-Item -LiteralPath $parameters).Length -le 5242880){
    $text=[IO.File]::ReadAllText($parameters)
    if($text -match 'applicationVersion="(\d+\.\d+\.\d+(?:\.\d+)?)"'){$version=$Matches[1];$source='Installed vendor product metadata'}
}
if(Test-Path -LiteralPath $archivePath -PathType Leaf){
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    $archive=[IO.Compression.ZipFile]::OpenRead($archivePath)
    try{
        $entry=$archive.GetEntry('META-INF/MANIFEST.MF')
        if($entry){$reader=[IO.StreamReader]::new($entry.Open());try{$manifest=$reader.ReadToEnd()}finally{$reader.Dispose()}
            if($manifest -match '(?m)^Application-Version:\s*(\d+\.\d+\.\d+(?:\.\d+)?)(?:[-+][^\r\n]*)?\s*$'){$applicationRelease=$Matches[1]}
        }
    }finally{$archive.Dispose()}
}
if(-not $version){
    $entries=@(Get-ChildItem 'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall','HKLM:\SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall' -ErrorAction SilentlyContinue |
        Get-ItemProperty | Where-Object {$_.DisplayName -match '^DoseWatch(?:\s|$)' -and $_.DisplayVersion -match '^\d+\.\d+\.\d+(?:\.\d+)?$' -and
        $_.InstallLocation -and ([string]$_.InstallLocation).TrimEnd('\') -ieq $root})
    $versions=@($entries | Select-Object -ExpandProperty DisplayVersion -Unique)
    if($versions.Count -eq 1){$version=$versions[0];$source='Installed DoseWatch registry entry'}
}
if(-not $version){throw '[UPGRADE_VERSION_UNKNOWN] Cannot determine the installed product version at this root. No upgrade was started.'}
if($ValidateTarget){
    if($Config.upgrade_target_version -notmatch '^\d+\.\d+\.\d+(?:\.\d+)?$'){throw '[UPGRADE_TARGET_REQUIRED] Select a numeric target DW version.'}
    function Normalize-Version([string]$value){$parts=@($value.Split('.'));while($parts.Count -lt 4){$parts+='0'};return [version]($parts -join '.')}
    if((Normalize-Version $Config.upgrade_target_version) -le (Normalize-Version $version)){throw '[UPGRADE_NOT_NEWER] The target must be newer than the installed version. Reinstall and downgrade are not upgrades.'}
    if($Config.upgrade_from_version -and (Normalize-Version $Config.upgrade_from_version) -ne (Normalize-Version $version)){throw '[UPGRADE_VERSION_CHANGED] The installed version changed since review. Inspect and review this VM again.'}
}
$backup=$null
if(-not $ValidateTarget){
    $folders=@((Join-Path $root 'backups'),(Join-Path ([IO.Path]::GetPathRoot($root)) 'DW_Backup'))
    if($Config.staging_dir){$folders+=Join-Path ([string]$Config.staging_dir) 'backups'}
    if($Config.backup_dir){$folders+=[string]$Config.backup_dir}
    $candidates=@(foreach($folder in @($folders|Select-Object -Unique)){
        if(Test-Path -LiteralPath $folder -PathType Container){
            Get-ChildItem -LiteralPath $folder -File -Recurse -Depth 2 -Filter '*.sql*' -ErrorAction SilentlyContinue |
                Where-Object {$_.Length -gt 0 -and $_.Name -match '\.sql(?:\.gz|\.zip)?$'} | Select-Object -First 500
        }
    })
    $backup=$candidates|Sort-Object LastWriteTimeUtc -Descending|Select-Object -First 1
}
[pscustomobject]@{version=$version;application_release=$applicationRelease;install_root=$root;role=$role;source=$source;backup_reference=$(if($backup){$backup.FullName}else{$null});backup_modified=$(if($backup){$backup.LastWriteTimeUtc.ToString('o')}else{$null})}
