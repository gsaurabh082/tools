# Executes the production workflow logic against isolated workspace fixtures.
# Service, HTTP, scheduled-task and remoting calls are mocked; no VM or real service is changed.
$ErrorActionPreference='Stop'
$script:fixtureRoot=Join-Path (Split-Path -Parent $PSScriptRoot) ('tmp\manual-fixture-'+[guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $script:fixtureRoot -Force | Out-Null
$source=[IO.File]::ReadAllText((Join-Path $PSScriptRoot 'manual-workflows.ps1'))
$tokens=$null;$parseErrors=$null
$ast=[Management.Automation.Language.Parser]::ParseInput($source,[ref]$tokens,[ref]$parseErrors)
if($parseErrors.Count){throw 'Workflow script did not parse.'}
# Production paths reject user-profile directories. For these fixtures only, replace path resolution
# with a stricter guard that permits writes solely below this randomly named workspace directory.
$replacements=@{
    'Ordinary-Path'='function Ordinary-Path([string]$Path){$resolved=[IO.Path]::GetFullPath($Path);if($resolved -ine $script:fixtureRoot -and -not $resolved.StartsWith($script:fixtureRoot+"\",[StringComparison]::OrdinalIgnoreCase)){throw "Fixture escaped its workspace"};return $resolved}'
    'Port-Open'='function Port-Open([string]$HostName,[int]$Port){return $true}'
}
$functions=@($ast.FindAll({param($node)$node -is [Management.Automation.Language.FunctionDefinitionAst] -and $node.Name -in @('Ordinary-Path','Port-Open')},$true)) | Sort-Object {$_.Extent.StartOffset} -Descending
foreach($function in $functions){$source=$source.Substring(0,$function.Extent.StartOffset)+$replacements[$function.Name]+$source.Substring($function.Extent.EndOffset)}
$configured=[ScriptBlock]::Create($source)
$script:mutations=@()
function Get-Service {
    param($Name,$ErrorAction)
    if(-not $Name){$Name='GE_Manual_Entry'}
    $service=[pscustomobject]@{Name=$Name;DisplayName=$Name;Status='Running'}
    $service | Add-Member ScriptMethod WaitForStatus {param($state,$timeout)$this.Status=$state}
    return $service
}
function Stop-Service {param($Name,[switch]$NoWait,$ErrorAction)$script:mutations+='stop:'+ $Name}
function Start-Service {param($Name,$ErrorAction)$script:mutations+='start:'+ $Name}
function Invoke-WebRequest {param($Uri,[switch]$UseBasicParsing,$TimeoutSec)return [pscustomobject]@{StatusCode=200}}
function Stop-ScheduledTask {param($TaskName,$ErrorAction)}
function Unregister-ScheduledTask {param($TaskName,$Confirm,$ErrorAction)}
function Quote-PS([string]$Value){return "'"+$Value.Replace("'","''")+"'"}
function Invoke-InteractiveTask {
    param($Name,$Runner,$Marker,$RunAs,$WorkingDirectory)
    Set-Content -LiteralPath $Marker -Value 0
    Set-Content -LiteralPath (Join-Path $WorkingDirectory 'main\PreCheck.xml') -Value '<test-results><test-suite><test-case name="fixture test" result="SUCCESS"/></test-suite></test-results>'
    Set-Content -LiteralPath (Join-Path $WorkingDirectory 'PreCheck_OnlineReport.html') -Value '<table><tr><td>Fixture pass</td></tr></table>'
}
function Assert($Condition,[string]$Message){if(-not $Condition){throw "FAILED: $Message"}}
function Run-Workflow($Config,[string]$Action){
    $output=[Collections.Generic.List[string]]::new();$script:lastFailure=$null
    try{& $configured $Config $Action | ForEach-Object {$output.Add([string]$_)}}catch{$script:lastFailure=$_.Exception.Message}
    $last=@($output | Where-Object {$_.StartsWith('[DWMANUAL]')} | Select-Object -Last 1)
    Assert ($last.Count -eq 1) "Structured report for $Action"
    return $last[0].Substring(10) | ConvertFrom-Json
}

$root=Join-Path $script:fixtureRoot 'SerphyDose'
$config=[pscustomobject]@{host='core2';role='core-slave';install_root=$root;staging_dir=$script:fixtureRoot;apply=$false;plan_token='';noise_score=$false;dw_port=8080;dl_port=9080;db_port=3306;https=$false;
    peers=@([pscustomobject]@{host='db';role='database'},[pscustomobject]@{host='core';role='core-master'},[pscustomobject]@{host='core2';role='core-slave'},[pscustomobject]@{host='link';role='link-master'});
    my_ini=(Join-Path $script:fixtureRoot 'my.ini');mysql_path='';db_user='root';db_password='';core_servers=2;link_servers=1;max_connections=$null;
    delayed_start=$false;manual_entry_port=6080;checks_engine_dir='';zip_url='';username='Admin'}
$xmlPath=Join-Path $root 'servers\DWWildFly\standalone\configuration\standalone.xml'
New-Item -ItemType Directory -Path (Split-Path -Parent $xmlPath) -Force | Out-Null
$original='<server xmlns="urn:jboss:domain:20.0"><system-properties><property name="jms.client.id" value="DoseWatch"/></system-properties><subsystem><simple name="java:/resource/slaveServer" value="false" type="boolean"/></subsystem></server>'
[IO.File]::WriteAllText($xmlPath,$original)
$preview=Run-Workflow $config 'audit'
Assert (-not $script:lastFailure) "Audit preview: $script:lastFailure"
Assert ($preview.changes.Count -eq 3) 'Slave role, unique JMS id and JMS name are proposed'
Assert ([IO.File]::ReadAllText($xmlPath) -ceq $original) 'Preview cannot change the configuration'
$config.plan_token=$preview.plan_token;$config.apply=$true
[IO.File]::AppendAllText($xmlPath,' ')
$null=Run-Workflow $config 'audit'
Assert ($script:lastFailure -like '*changed since preview*') 'Concurrent configuration changes reject apply'
Assert ($script:mutations.Count -eq 0) 'Stale previews cannot stop a service'
$config.apply=$false;$preview=Run-Workflow $config 'audit'
$config.plan_token=$preview.plan_token;$config.apply=$true
$applied=Run-Workflow $config 'audit'
Assert (-not $script:lastFailure) "Audit apply: $script:lastFailure"
Assert $applied.applied 'Audit reports successful application'
Assert (Test-Path -LiteralPath $applied.backup_file) 'Audit saves a backup'
$updated=[IO.File]::ReadAllText($xmlPath)
Assert ($updated -match 'value="true"' -and $updated -match 'DoseWatch1' -and $updated -match 'dose-application1') 'XML namespace is preserved and intended changes are applied'
Assert ($script:mutations -contains 'stop:GE_DoseWatch' -and $script:mutations -contains 'start:GE_DoseWatch') 'Only the selected service is restarted'

$config.role='database';$config.apply=$false
[IO.File]::WriteAllText($config.my_ini,"[client]`r`nmax_connections=7`r`n[mysqld]`r`nmax_connections=151`r`nport=3306`r`n")
$preview=Run-Workflow $config 'dbconfig'
Assert (-not $script:lastFailure) "DB preview: $script:lastFailure"
Assert ($preview.changes[0].after -eq 250) 'Distributed recommendation includes topology sizing'
$config.apply=$true;$config.plan_token=$preview.plan_token
$applied=Run-Workflow $config 'dbconfig'
Assert (-not $script:lastFailure) "DB apply: $script:lastFailure"
$ini=[IO.File]::ReadAllText($config.my_ini)
Assert ($ini -match '\[client\]\s+max_connections=7') 'Client section is unchanged'
Assert ($ini -match '\[mysqld\]\s+max_connections=250') 'Only the mysqld setting is updated'
Assert (Test-Path -LiteralPath $applied.backup_file) 'DB configuration backup is created'
$config.apply=$false;$config.max_connections=32
$null=Run-Workflow $config 'dbconfig'
Assert ($script:lastFailure -like '*below the manual formula*') 'Insufficient explicit connection capacity is rejected'

$config.role='core-master'
$entry=Run-Workflow $config 'manualentry'
Assert (-not $script:lastFailure) "Manual Entry: $script:lastFailure"
Assert ($entry.manual_entry_port -eq 6080) 'Manual Entry returns its configured web port'
Assert ($script:mutations -contains 'start:GE_Manual_Entry') 'Manual Entry starts the specific installed service'

$engine=Join-Path $script:fixtureRoot 'checks-engine'
New-Item -ItemType Directory -Path (Join-Path $engine 'main') -Force | Out-Null
Set-Content -LiteralPath (Join-Path $engine 'checks-engine.bat') -Value 'fixture only'
Set-Content -LiteralPath (Join-Path $engine 'main\prechecks-main.ps1') -Value '# fixture only'
$config.checks_engine_dir=$engine
$engineReport=Run-Workflow $config 'checksengine'
Assert (-not $script:lastFailure) "Checks Engine: $script:lastFailure"
Assert ($engineReport.files.Count -eq 1) 'Fresh vendor HTML is imported'
Assert (@($engineReport.checks | Where-Object name -eq 'fixture test').Count -eq 1) 'XML test outcomes are imported'

# Reboot remoting is intercepted; script blocks containing shutdown are never executed.
$script:rebootCalls=0;$script:requests=0;$script:sleeps=0
function Invoke-Command {
    param($ComputerName,$Credential,$Authentication,$SessionOption,$ErrorAction,[switch]$UseSSL,$ScriptBlock,$ArgumentList)
    $script:requests++
    if($ScriptBlock.ToString().Contains('shutdown.exe')){$script:rebootCalls++;return}
    if($ArgumentList){return @{rebooted=$true;ready=$true}}
    return 12345
}
function Start-Sleep {param($Seconds)$script:sleeps++;if($script:sleeps -gt 3){throw 'Mocked reboot polling exceeded three attempts.'}}
$payload=@{host='fixture';username='Admin';password='fixture-private';role='database';db_port=3306;dw_port=8080;dl_port=9080;https=$false} | ConvertTo-Json -Compress
$encoded=[Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes($payload))
$rebootSource=[IO.File]::ReadAllText((Join-Path $PSScriptRoot 'manual-reboot.ps1')).Replace('__PAYLOAD__',$encoded)
$rebootOutput=& ([ScriptBlock]::Create($rebootSource))
Assert ($script:rebootCalls -eq 1 -and $script:requests -eq 3) 'Exactly one reboot is requested, followed by readiness polling'
Assert (($rebootOutput -join "`n") -match 'New boot confirmed') 'Reboot reports boot-time verification'
$diagnosticSource=[IO.File]::ReadAllText((Join-Path $PSScriptRoot 'diagnostic-snapshot.ps1'))
$diagnosticAST=[Management.Automation.Language.Parser]::ParseInput($diagnosticSource,[ref]$tokens,[ref]$parseErrors)
$protect=$diagnosticAST.Find({param($node)$node -is [Management.Automation.Language.FunctionDefinitionAst] -and $node.Name -eq 'Protect-Log'},$true)
. ([ScriptBlock]::Create($protect.Extent.Text))
$c=[pscustomobject]@{password='windows-private';db_password='database-private';license_key='license-private';zip_url='https://example/package?token=private'}
$safe=Protect-Log "password=unknown-private`r`nwindows-private database-private license-private https://example/package?token=private"
Assert ($safe -notmatch 'windows-private|database-private|license-private|unknown-private|token=private') 'Known credentials and labelled secret values are redacted from snapshots'
Write-Output 'PASS: XML preview/apply/backups, stale preview rejection, database sizing, scoped INI edits, Manual Entry, Checks Engine HTML/XML import, and mocked reboot readiness.'
