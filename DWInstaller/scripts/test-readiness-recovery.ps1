$ErrorActionPreference='Stop'
$script:repaired=0
function Test-Path { param($LiteralPath) return ($LiteralPath -like '*.deployed' -and $script:repaired -gt 0) }
function Get-CimInstance { @([pscustomobject]@{Name='java.exe';ExecutablePath='C:\SerphyDose\JDK\bin\java.exe';CommandLine='-DSERVICE_NAME=GE_DoseWatch DWWildFly'},[pscustomobject]@{Name='java.exe';ExecutablePath='C:\SerphyDose\JDK\bin\java.exe';CommandLine='-DSERVICE_NAME=GE_DoseWatch DWWildFly'}) }
function Invoke-WebRequest { [pscustomobject]@{StatusCode=200} }
function Start-Sleep {}
$repair=[Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes('param($InstallRoot) $script:repaired++'))
$source=[IO.File]::ReadAllText((Join-Path $PWD 'scripts\wait-application-ready.ps1')).Replace('__DW_RECOVERY__',$repair)
& ([scriptblock]::Create($source)) ([pscustomobject]@{role='core-master';install_root='C:\SerphyDose'}) -DuplicateGraceSeconds 0
if($script:repaired -ne 1){throw 'Expected exactly one recovery followed by HTTP verification.'}
Write-Output 'PASS: duplicate diagnosis, one recovery, deployment and HTTP verification.'
