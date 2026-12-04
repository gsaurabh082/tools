# Local orchestration fixture: remoting and copying are mocked, no VM is contacted.
$ErrorActionPreference='Stop'
$script:copies=@();$script:closed=0;$script:received=$null
$cfg=[pscustomobject]@{host='fixture';standalone_packages=[pscustomobject]@{
    chrome=[pscustomobject]@{id='Google.Chrome';version='1.2';kind='msi';sha256=('a'*64);server_file='C:\fixture\verified.msi'}}}
$credential='fixture';$sessionOptions='fixture';$operationTimeout=1000;$operation='tools'
$remoteBlock={param($config,$kind)'fixture remote action'}
function New-PSSession {param($ComputerName,$Credential,$Authentication,$SessionOption,$ErrorAction,[switch]$UseSSL)return 'fixture-session'}
function Invoke-Command {
    param($Session,$ScriptBlock,$ArgumentList,$ErrorAction)
    if($ScriptBlock.ToString().Contains('Get-Command winget.exe')){return $false}
    if($ScriptBlock.ToString().Contains('DoseWatchVmTools\Transfers')){return 'C:\ProgramData\DoseWatchVmTools\Transfers\fixture'}
    $script:received=$ArgumentList[0]
}
function Copy-Item {param($LiteralPath,$Destination,$ToSession,$ErrorAction)$script:copies+=@{source=$LiteralPath;destination=$Destination;session=$ToSession}}
function Remove-PSSession {param($Session,$ErrorAction)$script:closed++}
& ([ScriptBlock]::Create([IO.File]::ReadAllText((Join-Path $PSScriptRoot 'utility-transport.ps1'))))
if($script:copies.Count -ne 1 -or $script:copies[0].session -ne 'fixture-session'){throw 'Verified installer was not copied over the authenticated session.'}
if($script:received.standalone_packages.chrome.staged_file -ne 'C:\ProgramData\DoseWatchVmTools\Transfers\fixture\chrome.msi'){throw 'The remote command did not receive its staged installer.'}
if($script:received.standalone_packages.chrome.PSObject.Properties['server_file']){throw 'The controller-local filename leaked into the remote config.'}
if($script:closed -ne 1){throw 'The utility session was not closed.'}
Write-Output 'PASS: authenticated WinRM transfer, remote staging, local-path removal and session cleanup.'
