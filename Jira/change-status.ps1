# Generic status changer: walks each issue toward a target status, filling required transition fields.
# Launched by run-change-status.bat. Auth: Jira Personal Access Token.
# Use it to (a) retry the issues that failed to Resolve, (b) push Resolved -> Verification Ready
# (the latter only works from an account that is offered that transition).

$ErrorActionPreference = 'Stop'
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12

$Base    = 'https://jira-dose.apps.ge-healthcare.net'
$Epics   = '"Epic Link" in (SD-18775,SD-18776,SD-18777,SD-18779)'
$Exclude = 'SD-18835','SD-18818','SD-18935'
$ResolutionText   = 'Bulk-resolved: work completed under this epic. (placeholder - bulk update)'
$VerificationText = 'Placeholder - bulk update. Formal verification to be confirmed by verifier.'
# Statuses that must pass through Resolved before Verification Ready; extra hops tried in this order.
$HopPreference = 'Resolve Issue','Pull Request','Start Progress','In Progress'

$sec = Read-Host 'Paste your Jira Personal Access Token' -AsSecureString
$tok = [Runtime.InteropServices.Marshal]::PtrToStringAuto([Runtime.InteropServices.Marshal]::SecureStringToBSTR($sec))
$Hdr = @{ Authorization = "Bearer $tok"; 'Content-Type' = 'application/json'; Accept = 'application/json' }

function Api($path, $method = 'GET', $body = $null) {
  $p = @{ Uri = "$Base$path"; Method = $method; Headers = $Hdr; UseBasicParsing = $true }
  # Send UTF-8 bytes: PS 5.1 otherwise mangles non-ASCII text (e.g. en dash) and Jira answers 400.
  if ($body) { $p.Body = [Text.Encoding]::UTF8.GetBytes(($body | ConvertTo-Json -Depth 8 -Compress)); $p.ContentType = 'application/json; charset=utf-8' }
  Invoke-RestMethod @p
}
function ErrBody($e) {
  try {
    $resp = $e.Exception.Response
    if ($resp) { $st = $resp.GetResponseStream(); if ($st.CanSeek) { $st.Position = 0 }
                 $sr = New-Object IO.StreamReader($st); $sr.DiscardBufferedData(); $txt = $sr.ReadToEnd(); $sr.Close()
                 if ($txt) { return $txt.Substring(0, [Math]::Min(250, $txt.Length)) } }
  } catch {}
  if ($e.ErrorDetails.Message) { return $e.ErrorDetails.Message }
  return $e.Exception.Message
}
function Err($e) { $m = ErrBody $e; $m.Substring(0, [Math]::Min(300, $m.Length)) }

$me = Api '/rest/api/2/myself'
Write-Host "Signed in as: $($me.displayName) [$($me.name)]" -ForegroundColor Green

$target = Read-Host "Target status [default: Verification Ready]"
if ([string]::IsNullOrWhiteSpace($target)) { $target = 'Verification Ready' }
$extra = Read-Host "Extra JQL filter (e.g. status = Reopened) or Enter for none"
$jql = $Epics; if ($extra) { $jql += " AND ($extra)" }
$jql += " AND status != `"$target`" AND status != Obsolete"
Write-Host "`nMode:  [1] Dry run   [2] Test ONE issue   [3] Run ALL"
$mode = Read-Host 'Choose 1/2/3'

if ($mode -eq '2') { $keys = @(Read-Host 'Issue key') }
else {
  $r = Api ("/rest/api/2/search?jql=" + [uri]::EscapeDataString($jql) + "&fields=status&maxResults=500")
  $keys = $r.issues | Where-Object { $Exclude -notcontains $_.key } | ForEach-Object { $_.key }
}
Write-Host "$($keys.Count) issues -> $target" -ForegroundColor Cyan
if ($mode -eq '1') { $keys -join ', '; Read-Host "`nPress Enter to close"; exit }
if ($mode -eq '3' -and (Read-Host "Type YES to proceed") -ne 'YES') { exit }

function Fill($fields, $issueFields) {
  # Build a value for every REQUIRED field on the transition screen.
  $out = @{}
  foreach ($prop in $fields.PSObject.Properties) {
    $f = $prop.Value; if (-not $f.required) { continue }
    $id = $prop.Name; $type = $f.schema.type
    if ($id -eq 'resolution') { $out[$id] = @{ name = 'Fixed' } }
    elseif ($id -eq 'customfield_10401') { $out[$id] = if ($issueFields.$id) { $issueFields.$id } else { $ResolutionText } }
    elseif ($id -eq 'customfield_10402' -or $id -eq 'customfield_10412') { $out[$id] = if ($issueFields.$id) { $issueFields.$id } else { $VerificationText } }
    elseif ($type -eq 'string') { $out[$id] = 'N/A - bulk update' }
    elseif ($type -eq 'option' -and $f.allowedValues) { $out[$id] = @{ id = $f.allowedValues[0].id } }
    elseif ($type -eq 'array' -and $f.allowedValues) { $out[$id] = @(@{ id = $f.allowedValues[0].id }) }
  }
  $out
}

$ok = @(); $stuck = @()
foreach ($k in $keys) {
  try {
    for ($hop = 0; $hop -lt 6; $hop++) {
      $iss = Api "/rest/api/2/issue/${k}?fields=status,customfield_10401,customfield_10402,customfield_10412"
      $cur = $iss.fields.status.name
      if ($cur -eq $target) { break }
      $t = (Api "/rest/api/2/issue/${k}/transitions?expand=transitions.fields").transitions
      $tr = $t | Where-Object { $_.to.name -eq $target } | Select-Object -First 1
      if (-not $tr) {
        foreach ($n in $HopPreference) { $tr = $t | Where-Object { $_.name -eq $n } | Select-Object -First 1; if ($tr) { break } }
      }
      if (-not $tr) { throw "no path from '$cur'. Offered: " + (($t | ForEach-Object { $_.name + '->' + $_.to.name }) -join ', ') }
      if ($tr.name -eq 'Resolve Issue') {
        # Persist Resolution + Verification text ON THE ISSUE first (the workflow check reads saved values).
        $r1 = $iss.fields.customfield_10401; if ([string]::IsNullOrWhiteSpace($r1)) { $r1 = $ResolutionText }
        $v1 = $iss.fields.customfield_10402; if ([string]::IsNullOrWhiteSpace($v1)) { $v1 = $VerificationText }
        try { Api "/rest/api/2/issue/$k" 'PUT' @{ fields = @{ customfield_10401 = $r1; customfield_10402 = $v1 } } | Out-Null }
        catch { throw ("pre-save of Resolution/Verification failed: " + (ErrBody $_)) }
      }
      $body = @{ transition = @{ id = $tr.id } }
      $fl = Fill $tr.fields $iss.fields
      if ($fl.Count) { $body.fields = $fl }
      Api "/rest/api/2/issue/${k}/transitions" 'POST' $body | Out-Null
    }
    $final = (Api "/rest/api/2/issue/${k}?fields=status").fields.status.name
    if ($final -eq $target) { $ok += $k; Write-Host "OK      $k -> $final" -ForegroundColor Green }
    else { $stuck += [pscustomobject]@{ Key = $k; Status = $final; Reason = "ended at $final" }; Write-Host "STUCK   $k at $final" -ForegroundColor Yellow }
  } catch {
    $cur2 = try { (Api "/rest/api/2/issue/${k}?fields=status").fields.status.name } catch { '?' }
    $stuck += [pscustomobject]@{ Key = $k; Status = $cur2; Reason = (Err $_) }
    Write-Host "STUCK   $k at $cur2 : $(Err $_)" -ForegroundColor Yellow
  }
  Start-Sleep -Milliseconds 250
}
Write-Host "`nReached '$target': $($ok.Count).  Stuck: $($stuck.Count)." -ForegroundColor Cyan
if ($stuck.Count) {
  $f = Join-Path $PSScriptRoot 'change-status-stuck.csv'
  $stuck | Export-Csv $f -NoTypeInformation
  Write-Host "Details in $f  (send the 'Verification Ready' ones to the verifier)"
}
Read-Host 'Press Enter to close'
