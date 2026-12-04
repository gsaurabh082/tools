"""Check the schema bootstrap with a disposable mysql protocol fixture."""
import platform
import subprocess
import tempfile
import unittest
from pathlib import Path
import app


@unittest.skipUnless(platform.system() == 'Windows', 'Windows database runner')
class DatabaseBootstrapTests(unittest.TestCase):
    def test_local_schema_query_credentials_and_database_role(self):
        with tempfile.TemporaryDirectory(prefix='dw-schema-test-') as directory:
            folder=Path(directory)
            quote=lambda path: "'"+str(path).replace("'","''")+"'"
            script=r'''$ErrorActionPreference='Stop'
Add-Type -TypeDefinition @'
using System;
public class MysqlFixture {
    public static int Main(string[] args) {
        string command=string.Join(" ",args);
        string sql=Console.In.ReadToEnd();
        if(command.Contains("fixture-password") || Environment.GetEnvironmentVariable("MYSQL_PWD") != "fixture-password") return 21;
        if(!command.Contains("--host=127.0.0.1") || !command.Contains("--port=3310")) return 22;
        if(!sql.Contains("CREATE DATABASE IF NOT EXISTS serphydose CHARACTER SET = 'utf8' COLLATE = 'utf8_general_ci'")) return 23;
        Console.WriteLine("serphydose"); return 0;
    }
}
'@ -OutputType ConsoleApplication -OutputAssembly __EXE__
Set-Content -LiteralPath __VAR__ -Value "DB.install=true`ndb.username=root`ndb.password=fixture-password`ndb.serverPort=3310"
& __SCRIPT__ __VAR__ __EXE__
Set-Content -LiteralPath __VAR__ -Value 'DB.install=false'
& __SCRIPT__ __VAR__ 'C:\missing-mysql-fixture.exe'
Set-Content -LiteralPath __VAR__ -Value "DB.install=true`ndb.username=root"
$rejected=$false
try { & __SCRIPT__ __VAR__ __EXE__ } catch { $rejected=$_.Exception.Message -match 'username and password' }
if(-not $rejected){throw 'Missing credentials did not fail before executing mysql.'}
Write-Output 'PASS: vendor schema query, credential isolation and local database role.'
'''
            for marker,path in [('__EXE__',folder/'mysql-fixture.exe'),('__VAR__',folder/'test.varfile'),('__SCRIPT__',app.ROOT/'scripts'/'database-bootstrap.ps1')]:
                script=script.replace(marker,quote(path))
            result=subprocess.run([app._powershell_path(),'-NoProfile','-NonInteractive','-ExecutionPolicy','Bypass','-Command','-'],
                                  input=app._stdin_script(script),capture_output=True,text=True,env=app._powershell_env(),timeout=30)
            self.assertEqual(result.returncode,0,result.stdout+result.stderr)
            self.assertIn('PASS:',result.stdout)
            self.assertNotIn('fixture-password',result.stdout+result.stderr)
