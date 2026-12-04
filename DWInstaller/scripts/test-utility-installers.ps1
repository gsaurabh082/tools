# No real downloads/installers are run. All writes stay in a unique workspace fixture.
$ErrorActionPreference='Stop'
$script:fixtureRoot=Join-Path (Split-Path -Parent $PSScriptRoot) ('tmp\utility-fixture-'+[guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $script:fixtureRoot -Force | Out-Null
$source=[IO.File]::ReadAllText((Join-Path $PSScriptRoot 'vm-maintenance.ps1')).Replace('$env:ProgramData','$script:fixtureRoot')
$tokens=$null;$errors=$null;$ast=[Management.Automation.Language.Parser]::ParseInput($source,[ref]$tokens,[ref]$errors)
$run=$ast.Find({param($node)$node -is [Management.Automation.Language.FunctionDefinitionAst] -and $node.Name -eq 'Run-Bounded'},$true)
$fake='function Run-Bounded([string]$File,[string]$Arguments,[string]$Directory,[int]$Seconds){$script:started+=@{file=$File;arguments=$Arguments};$script:actionExitCode=0}'
$source=$source.Substring(0,$run.Extent.StartOffset)+$fake+$source.Substring($run.Extent.EndOffset)
$configured=[ScriptBlock]::Create($source)
function Get-Command {param($Name,$ErrorAction)return $null}
function Invoke-WebRequest {param($Uri,$OutFile,[switch]$UseBasicParsing,$TimeoutSec)[IO.File]::WriteAllText($OutFile,'fixture-installer')}
function Get-AuthenticodeSignature {param($LiteralPath)return [pscustomobject]@{Status='Valid'}}
function Assert($Condition,[string]$Message){if(-not $Condition){throw "FAILED: $Message"}}
$hashFile=Join-Path $script:fixtureRoot 'hash.txt';[IO.File]::WriteAllText($hashFile,'fixture-installer')
$sha=(Get-FileHash -LiteralPath $hashFile -Algorithm SHA256).Hash.ToLowerInvariant()
$config=[pscustomobject]@{packages=@('chrome','heidisql','notepadpp');timeout_seconds=120;standalone_packages=[pscustomobject]@{
    chrome=[pscustomobject]@{id='Google.Chrome';version='1.2.3';sha256=$sha;kind='msi';url='https://dl.google.com/setup.msi'}
    heidisql=[pscustomobject]@{id='HeidiSQL.HeidiSQL';version='1.2.3';sha256=$sha;kind='inno';url='https://github.com/HeidiSQL/HeidiSQL/releases/download/v1.2.3/setup.exe'}
    notepadpp=[pscustomobject]@{id='Notepad++.Notepad++';version='1.2.3';sha256=$sha;kind='nsis';url='https://github.com/notepad-plus-plus/notepad-plus-plus/releases/download/v1.2.3/setup.exe'}}}
$script:started=@();$out=& $configured $config 'tools'
Assert ($script:started.Count -eq 3) 'Three official installers are invoked without WinGet'
Assert ($script:started[0].arguments -match '/qn /norestart') 'Chrome MSI is silent and cannot request an immediate reboot'
Assert ($script:started[1].arguments -match '/VERYSILENT.*NORESTART') 'HeidiSQL uses its verified Inno switches'
Assert ($script:started[2].arguments -eq '/S') 'Notepad++ uses its verified NSIS switch'
$script:started=@();$config.packages=@('chrome');$config.standalone_packages.chrome.sha256='0'*64
$failed=$false
try{& $configured $config 'tools' | Out-Null}catch{$failed=$true}
Assert ($failed -and $script:started.Count -eq 0) 'Checksum mismatch prevents execution'
$config.standalone_packages.chrome.sha256=$sha;$config.standalone_packages.chrome.url='https://evil.example/setup.msi'
$failed=$false
try{& $configured $config 'tools' | Out-Null}catch{$failed=$true}
Assert ($failed -and $script:started.Count -eq 0) 'Untrusted origins cannot launch an installer'
Write-Output 'PASS: official standalone MSI/Inno/NSIS fallbacks, silent arguments, SHA256 gating and origin restrictions.'
