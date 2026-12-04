# Bulk "Resolve Issue" for the 4 epics (sets Resolution=Fixed + fills Resolution/Verification text).
# Launched by run-resolve.bat. Auth: Jira Personal Access Token (Profile > Personal Access Tokens).

$ErrorActionPreference = 'Stop'
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12

$Base    = 'https://jira-dose.apps.ge-healthcare.net'
$Epics   = 'SD-18775','SD-18776','SD-18777','SD-18779'
$Exclude = 'SD-18835','SD-18818','SD-18935'                      # previously Obsolete - left alone
$SkipStatuses = 'Resolved','Verification Ready','Obsolete','In Verification','Verified'
$ResolutionText   = 'Bulk-resolved: work completed under this epic. (placeholder - bulk update)'
$VerificationText = 'Placeholder - bulk update. Formal verification to be confirmed by verifier.'

# --- token (hidden input; never written to disk) ---
$sec = Read-Host 'Paste your Jira Personal Access Token' -AsSecureString
$tok = [Runtime.InteropServices.Marshal]::PtrToStringAuto([Runtime.InteropServices.Marshal]::SecureStringToBSTR($sec))
$H = @{ Authorization = "Bearer $tok"; 'Content-Type' = 'application/json'; Accept = 'application/json' }

function Api($path, $method = 'GET', $body = $null) {
  $p = @{ Uri = "$Base$path"; Method = $method; Headers = $H; UseBasicParsing = $true }
  if ($body) { $p.Body = [Text.Encoding]::UTF8.GetBytes(($body | ConvertTo-Json -Depth 8 -Compress)); $p.ContentType = 'application/json; charset=utf-8' }
  Invoke-RestMethod @p
}

$me = Api '/rest/api/2/myself'
Write-Host "Signed in as: $($me.displayName)" -ForegroundColor Green

Write-Host "`nMode:  [1] Dry run (list only)   [2] Test ONE issue   [3] Resolve ALL"
$mode = Read-Host 'Choose 1/2/3'

# --- collect issues ---
$issues = @()
if ($mode -eq '2') {
  $k = Read-Host 'Issue key to test (e.g. SD-19083)'
  $issues += Api "/rest/api/2/issue/$k`?fields=status,customfield_10401,customfield_10402"
} else {
  foreach ($e in $Epics) {
    $jql = [uri]::EscapeDataString("`"Epic Link`" = $e")
    $r = Api "/rest/api/2/search?jql=$jql&fields=status,customfield_10401,customfield_10402&maxResults=500"
    $issues += $r.issues
  }
}
$todo = $issues | Where-Object { $Exclude -notcontains $_.key -and $SkipStatuses -notcontains $_.fields.status.name }
Write-Host "`n$($issues.Count) issues found, $($todo.Count) to resolve." -ForegroundColor Cyan

if ($mode -eq '1') {
  $todo | ForEach-Object { "{0}  ({1})" -f $_.key, $_.fields.status.name }
  Read-Host "`nDry run only. Press Enter to close"; exit
}
if ($mode -eq '3') {
  $c = Read-Host "Type YES to resolve $($todo.Count) issues"
  if ($c -ne 'YES') { Write-Host 'Cancelled.'; Read-Host 'Press Enter to close'; exit }
}

# --- resolve ---
$ok = @(); $failed = @()
foreach ($i in $todo) {
  try {
    $t  = Api "/rest/api/2/issue/$($i.key)/transitions"
    $tr = $t.transitions | Where-Object { $_.name -eq 'Resolve Issue' } | Select-Object -First 1
    if (-not $tr) { $tr = $t.transitions | Where-Object { $_.name -match 'resolve' } | Select-Object -First 1 }
    if (-not $tr) { throw "no Resolve transition from '$($i.fields.status.name)'" }

    $f10401 = $i.fields.customfield_10401; if ([string]::IsNullOrWhiteSpace($f10401)) { $f10401 = $ResolutionText }
    $f10402 = $i.fields.customfield_10402; if ([string]::IsNullOrWhiteSpace($f10402)) { $f10402 = $VerificationText }

    $body = @{ transition = @{ id = $tr.id }
               fields = @{ resolution = @{ name = 'Fixed' }; customfield_10401 = $f10401; customfield_10402 = $f10402 } }
    Api "/rest/api/2/issue/$($i.key)/transitions" 'POST' $body | Out-Null
    $ok += $i.key
    Write-Host "OK      $($i.key)" -ForegroundColor Green
  } catch {
    $msg = $_.ErrorDetails.Message; if (-not $msg) { $msg = $_.Exception.Message }
    $failed += [pscustomobject]@{ Key = $i.key; Error = $msg.Substring(0, [Math]::Min(200, $msg.Length)) }
    Write-Host "FAILED  $($i.key)  $msg" -ForegroundColor Red
  }
  Start-Sleep -Milliseconds 250
}

Write-Host "`nResolve phase: $($ok.Count) resolved, $($failed.Count) failed." -ForegroundColor Cyan

# --- phase 2: Resolved -> Verification Ready (needs the verifier permission) ---
$vr = @(); $needVerifier = @()
$phase2 = $issues | Where-Object { $Exclude -notcontains $_.key -and @('Verification Ready','Obsolete','In Verification','Verified') -notcontains $_.fields.status.name }
foreach ($i in $phase2) {
  if ($failed.Key -contains $i.key) { continue }
  try {
    $t  = Api "/rest/api/2/issue/$($i.key)/transitions"
    $tr = $t.transitions | Where-Object { $_.to.name -eq 'Verification Ready' } | Select-Object -First 1
    if (-not $tr) { $needVerifier += $i.key; Write-Host "NO PERM $($i.key) (Verification Ready not offered to you)" -ForegroundColor Yellow; continue }
    Api "/rest/api/2/issue/$($i.key)/transitions" 'POST' @{ transition = @{ id = $tr.id } } | Out-Null
    $vr += $i.key
    Write-Host "VR      $($i.key)" -ForegroundColor Green
  } catch {
    $msg = $_.ErrorDetails.Message; if (-not $msg) { $msg = $_.Exception.Message }
    $failed += [pscustomobject]@{ Key = $i.key; Error = 'VR: ' + $msg.Substring(0, [Math]::Min(180, $msg.Length)) }
    Write-Host "FAILED  $($i.key)  $msg" -ForegroundColor Red
  }
  Start-Sleep -Milliseconds 250
}
Write-Host "`nVerification Ready: $($vr.Count) moved, $($needVerifier.Count) need the verifier." -ForegroundColor Cyan
if ($needVerifier.Count) {
  $nv = Join-Path $PSScriptRoot 'needs-verifier.txt'
  $needVerifier | Set-Content $nv
  Write-Host "Keys for the verifier saved to $nv (use: key in (...) in Jira Bulk Change)"
}
if ($failed.Count) {
  $log = Join-Path $PSScriptRoot 'resolve-failures.csv'
  $failed | Export-Csv $log -NoTypeInformation
  Write-Host "Failures saved to $log"
}
Read-Host 'Press Enter to close'
