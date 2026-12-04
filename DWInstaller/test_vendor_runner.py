"""Exercise the real process runner against a disposable fake vendor executable."""
import platform
import subprocess
import tempfile
import unittest
from pathlib import Path

import app


@unittest.skipUnless(platform.system() == 'Windows', 'Windows installer process runner')
class VendorRunnerTests(unittest.TestCase):
    def test_generated_environment_secrets_are_redacted_even_in_wide_output(self):
        lines = ['GE_BAO_MEDIA_SERVICE_SECRET_ID=fixture-generated VAULT_ADDR=https://localhost:8200',
                 'Changing en var GE_DOSEVAULT_TRUSTSTORE_PASSWORD from null to fixture-generated',
                 'GE_BAO_STATIC_KEY with the value fixture-generated']
        for text in lines + ['\x00'.join(lines[0])]:
            clean = app._redact(text, {})
            self.assertNotIn('fixture-generated', clean)
            self.assertNotIn('\x00', clean)
            self.assertIn('[redacted]', clean)

    def test_unattended_arguments_exit_failure_and_silent_timeout(self):
        remote = app._remote_script({'host': 'fixture', 'username': 'u', 'password': 'p'}, 'install')
        runner = 'function Invoke-ConsoleInstall' + remote.split('function Invoke-ConsoleInstall', 1)[1].split("    if ($op -eq 'check')", 1)[0]
        with tempfile.TemporaryDirectory(prefix='dw-vendor-test-') as folder:
            exe = str(Path(folder) / 'fixture.exe').replace("'", "''")
            script = r'''$ErrorActionPreference='Stop'
Add-Type -TypeDefinition @'
using System;
using System.Threading;
public class VendorFixture {
    public static int Main(string[] args) {
        if (args[args.Length-1] == "hang") { Thread.Sleep(30000); return 0; }
        Console.WriteLine(string.Join(" ", args));
        Console.WriteLine("password=fixture-sensitive");
        return args[args.Length-1] == "fail" ? 17 : 0;
    }
}
'@ -OutputAssembly '__EXE__' -OutputType ConsoleApplication
'''.replace('__EXE__', exe) + runner + r'''
$dwExpectedBytes=0
$output=@(Invoke-ConsoleInstall '__EXE__' 'ok' $env:TEMP)
if (($output -join "`n") -notmatch '-q -console -overwrite -varfile ok') { throw 'Wrong unattended arguments.' }
if (($output -join "`n") -match 'fixture-sensitive') { throw 'Secret was exposed.' }
$failed=$false
try { Invoke-ConsoleInstall '__EXE__' 'fail' $env:TEMP | Out-Null } catch { $failed=$_.Exception.Message -match 'code 17' }
if (-not $failed) { throw 'A vendor failure was reported as success.' }
$timedOut=$false
$clock=[Diagnostics.Stopwatch]::StartNew()
try { Invoke-ConsoleInstall '__EXE__' 'hang' $env:TEMP 2 | Out-Null } catch { $timedOut=$_.Exception.Message -match 'within 2 seconds' }
if (-not $timedOut -or $clock.Elapsed.TotalSeconds -gt 15) { throw 'Silent installer deadline did not work.' }
if (Get-Process -Name 'fixture' -ErrorAction SilentlyContinue | Where-Object {$_.Path -eq '__EXE__'}) { throw 'Timed out installer still runs.' }
Write-Output 'PASS: unattended mode, redaction, exit status and silent timeout.'
'''.replace('__EXE__', exe)
            result = subprocess.run([app._powershell_path(), '-NoProfile', '-NonInteractive', '-ExecutionPolicy', 'Bypass', '-Command', '-'],
                                    input=app._stdin_script(script), capture_output=True, text=True,
                                    env=app._powershell_env(), timeout=45)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn('PASS:', result.stdout)


if __name__ == '__main__':
    unittest.main()
