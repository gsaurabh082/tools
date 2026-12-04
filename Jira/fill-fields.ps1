# Fill the "Resolution" (customfield_10401) and "Verification" (customfield_10402) text fields
# on every issue in the 4 epics, WITHOUT changing status. Run this first, then the status script.
# Launched by run-fill-fields.bat. Auth: Jira Personal Access Token.

$ErrorActionPreference = 'Stop'
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12

$Base    = 'https://jira-dose.apps.ge-healthcare.net'
# Applies ONLY to this result set:
$Jql     = '"Epic Link" IN (SD-18775, SD-18776, SD-18777, SD-18779) AND status = Reopened'
$Exclude = @()      # add keys here to skip them, e.g. 'SD-18835','SD-18818','SD-18935'
$ResolutionValue   = 'Fixed'
$VerificationValue = 'Dummy - bulk update. Formal verification to be confirmed by verifier.'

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
  try { $resp = $e.Exception.Response
        if ($resp) { $st = $resp.GetResponseStream(); if ($st.CanSeek) { $st.Position = 0 }
                     $sr = New-Object IO.StreamReader($st); $sr.DiscardBufferedData(); $t = $sr.ReadToEnd(); $sr.Close()
                     if ($t) { return $t.Substring(0, [Math]::Min(250, $t.Length)) } } } catch {}
  if ($e.ErrorDetails.Message) { return $e.ErrorDetails.Message }
  return $e.Exception.Message
}

$me = Api '/rest/api/2/myself'
Write-Host "Signed in as: $($me.displayName)" -ForegroundColor Green

Write-Host "`nHow to treat a Resolution field that ALREADY has text:"
Write-Host "  [1] Keep it, only fill empty ones (safe, default)"
Write-Host "  [2] Append '$ResolutionValue' on a new line"
Write-Host "  [3] Replace it with '$ResolutionValue' (loses existing text - a backup CSV is saved)"
$res = Read-Host 'Choose 1/2/3 [1]'; if (-not $res) { $res = '1' }

Write-Host "`nMode:  [1] Dry run   [2] Test ONE issue   [3] Run ALL"
$mode = Read-Host 'Choose 1/2/3'

if ($mode -eq '2') { $keys = @(Read-Host 'Issue key') }
else {
  $r = Api ("/rest/api/2/search?jql=" + [uri]::EscapeDataString($Jql) + "&fields=key&maxResults=500")
  $keys = $r.issues | Where-Object { $Exclude -notcontains $_.key } | ForEach-Object { $_.key }
}
Write-Host "$($keys.Count) issues" -ForegroundColor Cyan

$backup = @(); $ok = 0; $skipped = 0; $failed = @()
foreach ($k in $keys) {
  try {
    $i = Api "/rest/api/2/issue/${k}?fields=customfield_10401,customfield_10402"
    $old1 = $i.fields.customfield_10401; $old2 = $i.fields.customfield_10402
    $new1 = $old1; $new2 = $old2

    if ([string]::IsNullOrWhiteSpace($old1)) { $new1 = $ResolutionValue }
    elseif ($res -eq '2' -and $old1 -notmatch [regex]::Escape($ResolutionValue)) { $new1 = "$old1`r`n`r`n$ResolutionValue" }
    elseif ($res -eq '3') { $new1 = $ResolutionValue }
    if ([string]::IsNullOrWhiteSpace($old2)) { $new2 = $VerificationValue }

    if ($new1 -eq $old1 -and $new2 -eq $old2) { $skipped++; continue }
    if ($mode -eq '1') { Write-Host "WOULD   $k  res:'$([string]$old1)'.Length=$(([string]$old1).Length) ver:empty=$([string]::IsNullOrWhiteSpace($old2))"; continue }

    $backup += [pscustomobject]@{ Key = $k; OldResolution = $old1; OldVerification = $old2 }
    Api "/rest/api/2/issue/$k" 'PUT' @{ fields = @{ customfield_10401 = $new1; customfield_10402 = $new2 } } | Out-Null
    $ok++; Write-Host "OK      $k" -ForegroundColor Green
  } catch {
    $failed += [pscustomobject]@{ Key = $k; Error = (ErrBody $_) }
    Write-Host "FAILED  $k  $(ErrBody $_)" -ForegroundColor Red
  }
  Start-Sleep -Milliseconds 200
}
Write-Host "`nUpdated: $ok   Already fine: $skipped   Failed: $($failed.Count)" -ForegroundColor Cyan
if ($backup.Count) { $b = Join-Path $PSScriptRoot 'fill-fields-backup.csv'; $backup | Export-Csv $b -NoTypeInformation; Write-Host "Previous values backed up to $b" }
if ($failed.Count) { $f = Join-Path $PSScriptRoot 'fill-fields-failures.csv'; $failed | Export-Csv $f -NoTypeInformation; Write-Host "Failures: $f" }
Read-Host 'Press Enter to close'
