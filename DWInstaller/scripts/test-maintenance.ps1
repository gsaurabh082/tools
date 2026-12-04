# Actual bounded child-process tests; no VM, services or installed applications are changed.
$ErrorActionPreference='Stop'
$source=Join-Path $PSScriptRoot 'vm-maintenance.ps1'
$configured=[ScriptBlock]::Create([IO.File]::ReadAllText($source))
$fixtureTemp=Join-Path (Split-Path -Parent $PSScriptRoot) ('tmp\command-fixture-'+[guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $fixtureTemp -Force | Out-Null
$env:TEMP=$fixtureTemp
# Do not change host ACLs in the process fixture; actual VM scripts retain the private ACL.
function Set-Acl {param($LiteralPath,$AclObject)}
$before=@(Get-ChildItem -LiteralPath $env:TEMP -Filter 'DWCommand-*.ps1' -File | Select-Object -ExpandProperty FullName)
$config=[pscustomobject]@{command=('#'+('x'*14500)+"`r`nWrite-Output 'LONG_COMMAND_OK'");shell='powershell';working_directory=(Split-Path -Parent $PSScriptRoot);timeout_seconds=10}
$result=& $configured $config 'command'
if(($result -join "`n") -notmatch 'LONG_COMMAND_OK'){throw 'A supported long command did not execute.'}
$config.command='exit 7';$failed=$false
try{& $configured $config 'command' | Out-Null}catch{$failed=$_.Exception.Message -match 'code 7'}
if(-not $failed){throw 'A nonzero process exit was not reported as failure.'}
$after=@(Get-ChildItem -LiteralPath $env:TEMP -Filter 'DWCommand-*.ps1' -File | Select-Object -ExpandProperty FullName)
if(@($after | Where-Object {$_ -notin $before}).Count){throw 'Temporary command files were not cleaned up.'}
Write-Output 'PASS: long command execution, nonzero exit reporting and private command-file cleanup.'
