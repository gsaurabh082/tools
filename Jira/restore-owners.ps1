# Restore the original assignee on every issue in the 4 epics.
# Original = the "from" value of the FIRST assignee change made by YOUR account on/after the cutoff.
# Launched by run-restore-owners.bat. Auth: Jira Personal Access Token.

$ErrorActionPreference = 'Stop'
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12

$Base   = 'https://jira-dose.apps.ge-healthcare.net'
$Epics  = 'SD-18775','SD-18776','SD-18777','SD-18779'
$Cutoff = [datetime]'2026-10-16 00:00'      # start of the day the bulk changes were made (local time of Jira server)

$sec = Read-Host 'Paste your Jira Personal Access Token' -AsSecureString
$tok = [Runtime.InteropServices.Marshal]::PtrToStringAuto([Runtime.InteropServices.Marshal]::SecureStringToBSTR($sec))
$Hdr = @{ Authorization = "Bearer $tok"; 'Content-Type' = 'application/json'; Accept = 'application/json' }

function Api($path, $method = 'GET', $body = $null) {
  $p = @{ Uri = "$Base$path"; Method = $method; Headers = $Hdr; UseBasicParsing = $true }
  if ($body) { $p.Body = [Text.Encoding]::UTF8.GetBytes(($body | ConvertTo-Json -Depth 8 -Compress)); $p.ContentType = 'application/json; charset=utf-8' }
  Invoke-RestMethod @p
}

function ErrBody($e) {
  # Windows PowerShell 5.1 hides Jira's JSON error body; read it from the response stream.
  try {
    $resp = $e.Exception.Response
    if ($resp) {
      $st = $resp.GetResponseStream(); if ($st.CanSeek) { $st.Position = 0 }
      $sr = New-Object IO.StreamReader($st); $sr.DiscardBufferedData(); $txt = $sr.ReadToEnd(); $sr.Close()
      if ($txt) { return $txt.Substring(0, [Math]::Min(250, $txt.Length)) }
    }
  } catch {}
  if ($e.ErrorDetails.Message) { return $e.ErrorDetails.Message }
  return $e.Exception.Message
}

$me = Api '/rest/api/2/myself'
Write-Host "Signed in as: $($me.displayName) [$($me.name)]" -ForegroundColor Green
$who = Read-Host "Only undo assignee changes made by user '$($me.name)'? Press Enter for yes, or type another username"
if ([string]::IsNullOrWhiteSpace($who)) { $who = $me.name }

Write-Host "`nMode:  [1] Dry run (report only)   [2] Test ONE issue   [3] Restore ALL"
$mode = Read-Host 'Choose 1/2/3'

$keys = @()
if ($mode -eq '2') { $keys += (Read-Host 'Issue key (e.g. SD-19218)') }
else {
  foreach ($e in $Epics) {
    $jql = [uri]::EscapeDataString("`"Epic Link`" = $e")
    $keys += (Api "/rest/api/2/search?jql=$jql&fields=key&maxResults=500").issues.key
  }
}
Write-Host "$($keys.Count) issues to inspect..." -ForegroundColor Cyan

$plan = @()
foreach ($k in $keys) {
  $r = Api "/rest/api/2/issue/${k}?expand=changelog&fields=assignee"
  $cur = $r.fields.assignee
  $hist = $r.changelog.histories | Sort-Object { [datetime]$_.created }
  $first = $null
  foreach ($entry in $hist) {
    if ([datetime]$entry.created -lt $Cutoff) { continue }
    if ($entry.author.name -ne $who) { continue }
    $it = $entry.items | Where-Object { $_.field -eq 'assignee' } | Select-Object -First 1
    if ($it) { $first = $it; break }
  }
  if (-not $first) { continue }                                   # never reassigned by you -> leave
  $curKey = if ($cur) { $cur.key } else { $null }
  if ($first.from -eq $curKey) { continue }                       # already original
  $plan += [pscustomobject]@{
    Key = $k; CurrentAssignee = if ($cur) { $cur.displayName } else { '(none)' }
    RestoreToKey = $first.from; RestoreToName = $first.fromString
  }
}

Write-Host "`n$($plan.Count) issues need their assignee restored." -ForegroundColor Cyan
$csv = Join-Path $PSScriptRoot 'restore-owners-plan.csv'
$plan | Export-Csv $csv -NoTypeInformation
Write-Host "Plan saved to $csv (review it before running mode 3)"
$plan | Select-Object -First 15 | Format-Table -AutoSize

if ($mode -eq '1') { Read-Host "`nDry run only. Press Enter to close"; exit }
if ($mode -eq '3') {
  $c = Read-Host "Type YES to restore $($plan.Count) assignees"
  if ($c -ne 'YES') { Write-Host 'Cancelled.'; Read-Host 'Press Enter to close'; exit }
}

$ok = 0; $failed = @()
foreach ($p in $plan) {
  try {
    # Jira Server wants a USERNAME; history only has the user KEY -> look it up (cached).
    $uname = $null
    if (-not [string]::IsNullOrEmpty($p.RestoreToKey)) {
      if (-not $script:NameCache) { $script:NameCache = @{} }
      if ($script:NameCache.ContainsKey($p.RestoreToKey)) { $uname = $script:NameCache[$p.RestoreToKey] }
      else {
        $u = Api ("/rest/api/2/user?key=" + [uri]::EscapeDataString($p.RestoreToKey))
        if (-not $u.active) { throw "original assignee '$($u.displayName)' is inactive in Jira - cannot assign" }
        $uname = $u.name; $script:NameCache[$p.RestoreToKey] = $uname
      }
    }
    # Try 3 request shapes; keep the first that Jira accepts. (name = $null clears the assignee)
    $attempts = @(
      @{ Path = "/rest/api/2/issue/$($p.Key)/assignee"; Body = @{ name = $uname } },
      @{ Path = "/rest/api/2/issue/$($p.Key)";          Body = @{ fields = @{ assignee = @{ name = $uname } } } },
      @{ Path = "/rest/api/2/issue/$($p.Key)";          Body = @{ update = @{ assignee = @(@{ set = @{ name = $uname } }) } } }
    )
    $done = $false; $errs = @()
    foreach ($a in $attempts) {
      try { Api $a.Path 'PUT' $a.Body | Out-Null; $done = $true; break }
      catch { $errs += (ErrBody $_) }
    }
    if (-not $done) { throw ($errs -join ' || ') }
    $ok++
    Write-Host "OK      $($p.Key) -> $($p.RestoreToName) [$uname]" -ForegroundColor Green
  } catch {
    $msg = $_.ErrorDetails.Message; if (-not $msg) { $msg = $_.Exception.Message }
    $failed += [pscustomobject]@{ Key = $p.Key; Error = $msg.Substring(0, [Math]::Min(200, $msg.Length)) }
    Write-Host "FAILED  $($p.Key)  $msg" -ForegroundColor Red
  }
  Start-Sleep -Milliseconds 250
}
Write-Host "`nDone: $ok restored, $($failed.Count) failed." -ForegroundColor Cyan
if ($failed.Count) { $failed | Export-Csv (Join-Path $PSScriptRoot 'restore-owners-failures.csv') -NoTypeInformation }
Read-Host 'Press Enter to close'
