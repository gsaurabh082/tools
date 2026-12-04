Set-Location $PSScriptRoot
if (-not (Test-Path 'config.json')) {
  Write-Host 'config.json not found. Copy config.example.json to config.json and edit it first.'
  exit 1
}
python git_sync.py @args
