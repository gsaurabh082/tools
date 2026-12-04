$ErrorActionPreference='Stop'
$root=Join-Path (Split-Path -Parent $PSScriptRoot) ('tmp\upgrade-fixture-'+[guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path (Join-Path $root '.install4j') -Force | Out-Null
Set-Content -LiteralPath (Join-Path $root '.install4j\files.log') -Value 'fixture'
Set-Content -LiteralPath (Join-Path $root '.install4j\i4jparams.conf') -Value '<config applicationVersion="3.4.3" />'
Set-Content -LiteralPath (Join-Path $root 'retained-data.txt') -Value 'must remain unchanged'
$config=[pscustomobject]@{install_root=$root;role='database';upgrade_target_version='3.4.4';upgrade_from_version='3.4.3'}
$script=Join-Path $PSScriptRoot 'upgrade-preflight.ps1'
$info=& $script $config -ValidateTarget
if($info.version -ne '3.4.3'){throw 'Product version inspection failed.'}
foreach($target in @('3.4.3','3.4.3.0','3.4.2')){
    $config.upgrade_target_version=$target;$blocked=$false
    try{& $script $config -ValidateTarget | Out-Null}catch{if($_.Exception.Message -match '\[UPGRADE_NOT_NEWER\]'){$blocked=$true}else{throw}}
    if(-not $blocked){throw 'Reinstall or downgrade was not blocked.'}
}
$config.upgrade_target_version='3.4.4';$config.upgrade_from_version='3.4.2';$blocked=$false
try{& $script $config -ValidateTarget | Out-Null}catch{if($_.Exception.Message -match '\[UPGRADE_VERSION_CHANGED\]'){$blocked=$true}else{throw}}
if(-not $blocked){throw 'Changed source version was not blocked.'}
if((Get-Content -LiteralPath (Join-Path $root 'retained-data.txt')).Trim() -ne 'must remain unchanged'){throw 'Inspection modified data.'}
Write-Output 'PASS: product version inspection, newer target, same-version/downgrade blocking, changed-version blocking, and retained data.'
