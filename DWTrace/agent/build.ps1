# Builds the DWTrace agent, runs its tests and copies the jar to agent\dist\dwtrace-agent.jar (where DWTrace expects it).
# Needs JDK 17+ and Maven on PATH. Set $env:MVN_OFFLINE = '0' to allow downloading dependencies.
$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
$offline = if ($env:MVN_OFFLINE -eq '0') { @() } else { @('-o') }
$mvn = if ($env:MVN) { $env:MVN } else { 'mvn' }
& $mvn @offline verify
if ($LASTEXITCODE -ne 0) { throw 'Agent build failed.' }
New-Item -ItemType Directory -Force dist | Out-Null
Copy-Item target\dwtrace-agent.jar dist\dwtrace-agent.jar -Force
Write-Host "Built $PSScriptRoot\dist\dwtrace-agent.jar"
