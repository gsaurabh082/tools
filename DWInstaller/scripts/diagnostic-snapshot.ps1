param($c, [bool]$EmitReport = $true)
$ErrorActionPreference = 'Stop'
function Protect-Log([string]$Text) {
    foreach ($secret in @($c.password,$c.db_password,$c.license_key,$c.serphy_password,$c.admin_password,$c.current_root_password,$c.new_root_password,$c.zip_url)) {
        if ($secret) { $Text = $Text.Replace([string]$secret,'[redacted]') }
    }
    $Text = [regex]::Replace($Text,'(?im)([^\r\n]*(?:password|passwd|secret|token|license|authorization|patient)[^:=\r\n]*\s*[:=]\s*)[^\r\n]*','$1[redacted]')
    return [regex]::Replace($Text,'(https?://[^\s?"<>]+)\?[^\s"<>]*','$1?[redacted]')
}
$base = [IO.Path]::GetFullPath([string]$c.staging_dir).TrimEnd('\')
if ($base -notmatch '^[A-Za-z]:\\.+' -or $base -match '^[A-Za-z]:\\(?:Windows|Users|Program Files(?: \(x86\))?|ProgramData)(?:\\|$)') { throw 'Choose an ordinary staging directory.' }
$dest = if ($c.diagnostic_dir) { [string]$c.diagnostic_dir } else { Join-Path $base ('Diagnostics\' + [guid]::NewGuid().ToString('N')) }
if (-not ([IO.Path]::GetFullPath($dest)).StartsWith($base+'\',[StringComparison]::OrdinalIgnoreCase)) { throw 'Diagnostics must stay inside staging.' }
$ancestor=$dest
while($ancestor -and $ancestor.Length -gt 3){
    if((Test-Path -LiteralPath $ancestor) -and ((Get-Item -LiteralPath $ancestor -Force).Attributes -band [IO.FileAttributes]::ReparsePoint)){throw 'Diagnostic paths cannot traverse junctions or symbolic links.'}
    $ancestor=Split-Path -Parent $ancestor
}
New-Item -ItemType Directory -Path $dest -Force | Out-Null
# Snapshots can contain sensitive site information: limit the directory to SYSTEM and administrators.
$acl = Get-Acl -LiteralPath $dest
$acl.SetAccessRuleProtection($true,$false)
foreach ($sid in @('S-1-5-18','S-1-5-32-544')) {
    $identity = [Security.Principal.SecurityIdentifier]::new($sid)
    $acl.AddAccessRule([Security.AccessControl.FileSystemAccessRule]::new($identity,'FullControl','ContainerInherit,ObjectInherit','None','Allow'))
}
Set-Acl -LiteralPath $dest -AclObject $acl
$roots = @($env:TEMP,(Join-Path $env:TEMP '1'),(Join-Path $env:SystemRoot 'Temp'),
    (Join-Path $c.install_root 'log'),(Join-Path $c.install_root 'servers\DWWildFly\standalone\log'),
    (Join-Path $c.install_root 'servers\SLWildFly\standalone\log')) | Select-Object -Unique
$tempBase=Join-Path ([Environment]::GetFolderPath('LocalApplicationData')) 'Temp'
$roots+=@($tempBase)
if(Test-Path -LiteralPath $tempBase){$roots+=@(Get-ChildItem -LiteralPath $tempBase -Directory -ErrorAction SilentlyContinue | Where-Object {$_.Name -match '^\d+$'} | Select-Object -First 6 | Select-Object -ExpandProperty FullName)}
$roots=@($roots | Select-Object -Unique)
$files = @()
foreach ($root in $roots) {
    if (-not (Test-Path -LiteralPath $root -PathType Container)) { continue }
    foreach ($file in @(Get-ChildItem -LiteralPath $root -File -ErrorAction SilentlyContinue | Where-Object {
        $_.Name -match '^(installerLog\.log|i4j_log_DW_.*\.log|install4jError.*\.log|DoseWatch\.log(?:\.\d+)?|SerphyLink\.log(?:\.\d+)?|server\.log|events\.log|Listeners\..*\.log|objective_iq_scoring_service.*\.log|dcm4che.*\.log)$'
    } | Sort-Object LastWriteTime -Descending | Select-Object -First 8)) {
        if ($file.Attributes -band [IO.FileAttributes]::ReparsePoint) { continue }
        $sha = [Security.Cryptography.SHA256]::Create()
        try { $key = ([BitConverter]::ToString($sha.ComputeHash([Text.Encoding]::UTF8.GetBytes($file.FullName)))).Replace('-','').Substring(0,12) } finally { $sha.Dispose() }
        $name = $key+'-'+$file.Name
        $text = Protect-Log ((Get-Content -LiteralPath $file.FullName -Tail 100 -ErrorAction SilentlyContinue) -join "`r`n")
        if ($text.Length -gt 10000) { $text=$text.Substring($text.Length-10000) }
        [IO.File]::WriteAllText((Join-Path $dest $name),$text,[Text.UTF8Encoding]::new($false))
    }
}
if ($EmitReport) {
    foreach ($file in @(Get-ChildItem -LiteralPath $dest -File | Select-Object -First 12)) {
        $files += @{name=$file.Name;kind='text';content=[IO.File]::ReadAllText($file.FullName)}
    }
    $report = @{title='Preserved diagnostic snapshots';snapshot_dir=$dest;files=$files;checks=@(
        @{name='Log capture';status=$(if($files.Count){'pass'}else{'warning'});detail="$($files.Count) bounded log snapshots; review unexpected warnings and errors. Full raw logs remain on the VM."},
        @{name='Documentation directory';status=$(if(Test-Path -LiteralPath (Join-Path $c.install_root 'Documentation')){'pass'}else{'warning'});detail='Verify Service Manual and SOUP contents in the Documentation directory.'})}
    $docs=Join-Path $c.install_root 'Documentation'
    $names=if(Test-Path -LiteralPath $docs){@(Get-ChildItem -LiteralPath $docs -File -Recurse -Depth 2 | Select-Object -ExpandProperty Name)}else{@()}
    foreach($doc in @(@{label='Service Manual';pattern='DOC2954575|service.*manual'},@{label='SOUP documentation';pattern='SOUP|open.?source|third.?party'})){
        $found=@($names | Where-Object {$_ -match $doc.pattern})
        $report.checks+=@{name=$doc.label;status=$(if($found.Count){'pass'}else{'warning'});detail=$(if($found.Count){$found -join ', '}else{'Matching document not identified by filename; inspect Documentation manually.'})}
    }
    Write-Output ('[DWMANUAL]'+($report | ConvertTo-Json -Depth 12 -Compress))
    Write-Output "Diagnostics saved on the VM: $dest"
}
