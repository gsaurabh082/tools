import platform
import subprocess
import tempfile
import unittest
import zipfile
from pathlib import Path
import app


@unittest.skipUnless(platform.system()=='Windows','Windows ZIP extraction')
class ExtractionCheckpointTests(unittest.TestCase):
    def test_extraction_retry_retains_previous_files_and_generated_secrets(self):
        source=app._remote_script({'host':'fixture'},'install')
        helper='function Expand-CheckpointPackage'+source.split('function Expand-CheckpointPackage',1)[1].split("    if ($op -eq 'install')",1)[0]
        with tempfile.TemporaryDirectory(prefix='dw-extract-checkpoint-',dir=app.ROOT/'tmp') as directory:
            root=Path(directory);package=root/'package';package.mkdir()
            (package/'secrets.json').write_text('{"fixture":"retained"}')
            (package/'original-note.txt').write_text('retain this')
            archive=root/'dosewatch-installer.zip'
            with zipfile.ZipFile(archive,'w') as handle:handle.writestr('package-content.txt','verified fixture')
            script=r'''$ErrorActionPreference='Stop'
function Get-UrlHash($text){return 'fixture'}
# OneDrive directory flags differ from the ordinary VM staging volume.
function Get-Item {param($LiteralPath,[switch]$Force)
    $item=Microsoft.PowerShell.Management\Get-Item -LiteralPath $LiteralPath -Force:$Force
    if($item.PSIsContainer){$item | Add-Member NoteProperty Attributes ([IO.FileAttributes]::Directory) -Force}
    return $item
}
'''+helper
            script+="\n$c=@{zip_url='https://example.test/package.zip'}\n$stage='"+directory.replace("'","''")+"'\n"
            script+=r'''
$package=Join-Path $stage 'package';$zip=Join-Path $stage 'dosewatch-installer.zip'
Expand-CheckpointPackage $zip $package $stage
if(-not(Test-Path -LiteralPath (Join-Path $package 'package-content.txt'))){throw 'Fresh extraction is missing.'}
if((Get-Content -LiteralPath (Join-Path $package 'secrets.json') -Raw) -ne '{"fixture":"retained"}'){throw 'Generated credentials were not preserved.'}
$backups=@(Get-ChildItem -LiteralPath $stage -Directory -Filter 'package.previous-*')
if($backups.Count -ne 1 -or -not(Test-Path -LiteralPath (Join-Path $backups[0].FullName 'original-note.txt'))){throw 'Previous package was lost.'}
$marker=Get-Content -LiteralPath (Join-Path $stage 'package-info.json') -Raw | ConvertFrom-Json
if(-not $marker.downloaded -or -not $marker.complete){throw 'Completion checkpoint was not saved.'}
$bad=Join-Path $stage 'invalid.zip';Set-Content -LiteralPath $bad -Value 'invalid archive'
$failed=$false
try{Expand-CheckpointPackage $bad $package $stage}catch{$failed=$true}
if(-not $failed){throw 'Invalid ZIP was reported as successful.'}
$marker=Get-Content -LiteralPath (Join-Path $stage 'package-info.json') -Raw | ConvertFrom-Json
if($marker.complete){throw 'A failed extraction kept a successful checkpoint.'}
$retained=@(Get-ChildItem -LiteralPath $stage -Directory -Filter 'package.previous-*' | Where-Object {Test-Path -LiteralPath (Join-Path $_.FullName 'secrets.json')})
if($retained.Count -ne 2){throw 'Credential backups were lost after a failed extraction.'}
Write-Output 'PASS: real extraction retry, original package retention, generated credentials and failure checkpoint.'
'''
            result=subprocess.run([app._powershell_path(),'-NoProfile','-NonInteractive','-ExecutionPolicy','Bypass','-Command','-'],
                                  input=app._stdin_script(script),capture_output=True,text=True,env=app._powershell_env(),timeout=60)
            self.assertEqual(result.returncode,0,result.stdout+result.stderr)
            self.assertIn('PASS:',result.stdout)
