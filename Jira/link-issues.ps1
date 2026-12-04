# Link every issue in epic SD-18775 (all types) to SD-19034.
# Launched by run-link-issues.bat. Auth: Jira Personal Access Token.

$ErrorActionPreference = 'Stop'
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12

$Base   = 'https://jira-dose.apps.ge-healthcare.net'
$Source = 'SD-18775'      # default: epic whose issues get linked
$Target = 'SD-19034'      # default: issue they get attached to
$s = Read-Host "Source epic [$Source]  (e.g. SD-18776)";           if ($s) { $Source = $s.Trim().ToUpper() }
$t = Read-Host "Link them to this issue [$Target]  (e.g. SD-19095)"; if ($t) { $Target = $t.Trim().ToUpper() }
Write-Host "All issues (any type) in $Source will be linked to $Target" -ForegroundColor Yellow

$sec = Read-Host 'Paste your Jira Personal Access Token' -AsSecureString
$tok = [Runtime.InteropServices.Marshal]::PtrToStringAuto([Runtime.InteropServices.Marshal]::SecureStringToBSTR($sec))
$Hdr = @{ Authorization = "Bearer $tok"; Accept = 'application/json' }

function Api($path, $method = 'GET', $body = $null) {
  $p = @{ Uri = "$Base$path"; Method = $method; Headers = $Hdr; UseBasicParsing = $true }
  if ($body) { $p.Body = [Text.Encoding]::UTF8.GetBytes(($body | ConvertTo-Json -Depth 8 -Compress)); $p.ContentType = 'application/json; charset=utf-8' }
  Invoke-RestMethod @p
}
function ErrBody($e) {
  try { $resp = $e.Exception.Response
        if ($resp) { $st = $resp.GetResponseStream(); if ($st.CanSeek) { $st.Position = 0 }
                     $sr = New-Object IO.StreamReader($st); $sr.DiscardBufferedData(); $t = $sr.ReadToEnd(); $sr.Close()
                     if ($t) { return $t.Substring(0, [Math]::Min(250, $t.Length)) } } } catch {}
  if ($e.ErrorDetails.Message) { return $e.ErrorDetails.Message }
  return $e.Exception.Message
}

$me = Api '/rest/api/2/myself'
Write-Host "Signed in as: $($me.displayName)" -ForegroundColor Green
$t = Api "/rest/api/2/issue/${Target}?fields=summary,issuetype,status"
Write-Host "Target: $Target - $($t.fields.summary) [$($t.fields.issuetype.name), $($t.fields.status.name)]" -ForegroundColor Cyan

Write-Host "`nLink type:"
Write-Host "  [1] Relates          ($Target 'relates to' each issue)   <- default"
Write-Host "  [2] Child-Issue      ($Target 'is parent task of' each issue)"
Write-Host "  [3] Blocks           (each issue 'blocks' $Target)"
$lt = Read-Host 'Choose 1/2/3 [1]'; if (-not $lt) { $lt = '1' }
switch ($lt) {
  '2' { $type = 'Child-Issue'; $mk = { param($k) @{ type = @{ name = $type }; outwardIssue = @{ key = $Target }; inwardIssue = @{ key = $k } } } }
  '3' { $type = 'Blocks';      $mk = { param($k) @{ type = @{ name = $type }; outwardIssue = @{ key = $k };      inwardIssue = @{ key = $Target } } } }
  default { $type = 'Relates'; $mk = { param($k) @{ type = @{ name = $type }; outwardIssue = @{ key = $Target }; inwardIssue = @{ key = $k } } } }
}

Write-Host "`nMode:  [1] Dry run   [2] Test ONE issue   [3] Link ALL"
$mode = Read-Host 'Choose 1/2/3'

if ($mode -eq '2') { $keys = @(Read-Host 'Issue key') }
else {
  $jql = [uri]::EscapeDataString("`"Epic Link`" = $Source")
  $r = Api "/rest/api/2/search?jql=$jql&fields=issuelinks,issuetype,summary&maxResults=500"
  $keys = @()
  foreach ($i in $r.issues) {
    if ($i.key -eq $Target) { continue }
    $has = $i.fields.issuelinks | Where-Object { ($_.outwardIssue.key -eq $Target) -or ($_.inwardIssue.key -eq $Target) }
    if ($has) { Write-Host "SKIP    $($i.key) already linked to $Target" -ForegroundColor DarkGray; continue }
    $keys += $i.key
  }
}
Write-Host "$($keys.Count) issues to link ($type)" -ForegroundColor Cyan
if ($mode -eq '1') { $keys -join ', '; Read-Host "`nPress Enter to close"; exit }
if ($mode -eq '3' -and (Read-Host "Type YES to create $($keys.Count) links") -ne 'YES') { exit }

$ok = 0; $failed = @()
foreach ($k in $keys) {
  try {
    Api '/rest/api/2/issueLink' 'POST' (& $mk $k) | Out-Null
    $ok++; Write-Host "LINKED  $k" -ForegroundColor Green
  } catch {
    $failed += [pscustomobject]@{ Key = $k; Error = (ErrBody $_) }
    Write-Host "FAILED  $k  $(ErrBody $_)" -ForegroundColor Red
  }
  Start-Sleep -Milliseconds 200
}
Write-Host "`nLinked: $ok   Failed: $($failed.Count)" -ForegroundColor Cyan
if ($failed.Count) { $f = Join-Path $PSScriptRoot 'link-issues-failures.csv'; $failed | Export-Csv $f -NoTypeInformation; Write-Host "Failures: $f" }
Read-Host 'Press Enter to close'
