# Mocked contract tests: no real services, processes, registry entries or files are changed.
$ErrorActionPreference = 'Stop'
$targetScript = Join-Path $PSScriptRoot 'uninstall-dosewatch-complete.ps1'
$global:dwUninstallTestvirtualPaths = @{}
$global:dwUninstallTestremoved = @()
$global:dwUninstallTeststarted = @()
$global:dwUninstallTestsupplemental = @()
$global:dwUninstallTestfailVendor = $false
function Test-Path { param($LiteralPath,$Path,$PathType) $p=if($LiteralPath){$LiteralPath}else{$Path}; return $global:dwUninstallTestvirtualPaths.ContainsKey([string]$p) }
function Join-Path { param($Path,$ChildPath) return [IO.Path]::Combine([string]$Path,[string]$ChildPath) }
function Get-Item { param($LiteralPath,[switch]$Force) return [pscustomobject]@{Attributes=[IO.FileAttributes]::Normal} }
function Get-Content { param($LiteralPath) return @('openbao.install.location=D:','general.installLocation=C:','DB.dataDirLocation=F:/DoseWatch_Database') }
function Get-ChildItem { param($LiteralPath,[switch]$Recurse,[switch]$Force,$Attributes,$ErrorAction) return @() }
function Get-CimInstance { param($ClassName,$Filter) return @() }
function Get-Service { param($Name,$ErrorAction) return $null }
function Get-ItemProperty { param($Path,$ErrorAction) return @() }
function Get-ScheduledTask { param($TaskName,$ErrorAction) return $null }
function New-Item { param($ItemType,$Path,[switch]$Force) $global:dwUninstallTestvirtualPaths[[string]$Path]=$true }
function Set-Content { param($LiteralPath,$Encoding,[Parameter(ValueFromPipeline=$true)]$Value) process { $global:dwUninstallTestsupplemental += [string]$Value; $global:dwUninstallTestvirtualPaths[[string]$LiteralPath]=$true } }
function Move-Item { param($LiteralPath,$Destination) $global:dwUninstallTestvirtualPaths.Remove([string]$LiteralPath); $global:dwUninstallTestvirtualPaths[[string]$Destination]=$true }
function Remove-Item { param($LiteralPath,[switch]$Recurse,[switch]$Force,$ErrorAction) $global:dwUninstallTestremoved += [string]$LiteralPath; foreach($key in @($global:dwUninstallTestvirtualPaths.Keys)){if($key -eq $LiteralPath -or $key.StartsWith($LiteralPath+'\')){$global:dwUninstallTestvirtualPaths.Remove($key)}} }
function Start-Process { param($FilePath,$ArgumentList,[switch]$Wait,[switch]$PassThru,$WindowStyle) $global:dwUninstallTeststarted += [string]$ArgumentList; return [pscustomobject]@{ExitCode=$(if($global:dwUninstallTestfailVendor){1}else{0})} }
function Reset-Fixture {
    $global:dwUninstallTestvirtualPaths=@{'C:\SerphyDose'=$true;'C:\SerphyDose\uninstall.exe'=$true;'C:\SerphyDose\.install4j'=$true;'C:\SerphyDose\.install4j\files.log'=$true;'C:\SerphyDose\.install4j\response.varfile'=$true;'C:\SerphyDose\data'=$true;'D:\DoseWatch_Database'=$true}
    $global:dwUninstallTestremoved=@();$global:dwUninstallTeststarted=@();$global:dwUninstallTestsupplemental=@();$global:dwUninstallTestfailVendor=$false
}
function Assert-True($Condition,[string]$Text){if(-not $Condition){throw "FAILED: $Text"}}

Reset-Fixture
$plan = & $targetScript -PlanOnly
Assert-True ($global:dwUninstallTestremoved.Count -eq 0 -and $global:dwUninstallTeststarted.Count -eq 0) 'PlanOnly must not mutate anything'
Assert-True (($plan -join '\n') -match 'PLAN ONLY') 'PlanOnly output'

# Execution tests need admin identity only to pass the script's real local identity check.
# Instead of running elevated, test a temporary in-memory copy with only that check replaced.
$source = [IO.File]::ReadAllText($targetScript)
$source = $source.Replace("if (-not `$principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) { throw 'Run as Administrator on the DoseWatch VM.' }",'')
$configured = [ScriptBlock]::Create($source)
Reset-Fixture
$result = & $configured -Confirmation UNINSTALL -DataDisposition Preserve
Assert-True ($global:dwUninstallTestvirtualPaths.ContainsKey('C:\SerphyDose\data')) 'Retained data must be restored'
Assert-True (-not ($global:dwUninstallTestremoved -contains 'D:\DoseWatch_Database')) 'External database must not be deleted by default'
Assert-True (($global:dwUninstallTestsupplemental -join '\n') -match 'D:/GE_Install/OpenBao/config') 'OpenBao configuration must come from saved settings before root removal'
Assert-True (($global:dwUninstallTeststarted -join '\n') -match '-q -varfile') 'Vendor gets quiet and supplemental response-file arguments'
Assert-True (($result -join '\n') -match '\[DWSTEP:cleanup\]') 'Final progress marker'

Reset-Fixture
$result = & $configured -Confirmation UNINSTALL -DataDisposition Delete -ExternalDataPaths 'D:\DoseWatch_Database'
Assert-True ($global:dwUninstallTestremoved -contains 'D:\DoseWatch_Database') 'Explicit Delete mode removes the approved external database folder'

Reset-Fixture
$global:dwUninstallTestfailVendor=$true
$result = & $configured -Confirmation UNINSTALL -DataDisposition Preserve
Assert-True (($result -join '\n') -match '\[WARN\] Skipped: vendor uninstall') 'Vendor failure must remain visible as a warning'
Assert-True ($global:dwUninstallTestvirtualPaths.ContainsKey('C:\SerphyDose\data')) 'Retained paths are restored when vendor fails'
Assert-True ($global:dwUninstallTestremoved -contains 'C:\SerphyDose') 'Selected folder cleanup continues after an optional vendor failure'

Reset-Fixture
$global:dwUninstallTestvirtualPaths.Remove('C:\SerphyDose\.install4j\files.log')
$result = & $configured -Confirmation UNINSTALL -DataDisposition Preserve
Assert-True ($global:dwUninstallTeststarted.Count -eq 0) 'Missing install4j data must not launch the vendor'
Assert-True (($result -join '\n') -match '\[WARN\] Skipped: vendor uninstall') 'Missing vendor data warning must be visible'
Assert-True ($global:dwUninstallTestvirtualPaths.ContainsKey('C:\SerphyDose\data')) 'Retained data survives partial-install cleanup'

foreach($bad in @('C:\','C:\Windows','C:\Windows\System32','C:\ProgramData')) {
    $failed=$false
    try { & $configured -PlanOnly -DataDisposition Delete -ExternalDataPaths $bad | Out-Null } catch { $failed=$true }
    Assert-True $failed "Reject protected cleanup path $bad"
}
Write-Output 'PASS: PlanOnly, OpenBao settings, quiet arguments, retention, explicit deletion, vendor failure recovery, and protected paths.'
