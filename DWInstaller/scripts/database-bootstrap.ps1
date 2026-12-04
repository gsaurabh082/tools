param([Parameter(Mandatory=$true)][string]$VarfilePath,
      [string]$MysqlPath='C:\Program Files\MariaDB 10.11\bin\mysql.exe')
$ErrorActionPreference='Stop'
$settings=@{}
foreach($line in Get-Content -LiteralPath $VarfilePath){
    if($line -match '^\s*([^#!][^=]*?)\s*=\s*(.*)$'){$settings[$Matches[1].Trim()]=$Matches[2].Trim().Replace('\\','\').Replace('\:',':')}
}
if($settings['DB.install'] -ne 'true'){Write-Output 'Database schema preparation is owned by the database VM; skipped here.';return}
$mysql=$MysqlPath
if(-not (Test-Path -LiteralPath $mysql -PathType Leaf)){throw 'MariaDB mysql.exe is missing; cannot prepare the DoseWatch schema.'}
$port=if($settings['db.serverPort']){[int]$settings['db.serverPort']}else{3306}
if($port -lt 1 -or $port -gt 65535){throw 'Invalid database port in the response file.'}
$user=if($settings['db.username']){$settings['db.username']}else{'root'}
if($user -notmatch '^[A-Za-z0-9_.-]+$' -or -not $settings['db.password']){throw 'The response file needs a database username and password for schema preparation.'}
$info=[Diagnostics.ProcessStartInfo]::new()
$info.FileName=$mysql;$info.UseShellExecute=$false;$info.CreateNoWindow=$true
$info.RedirectStandardInput=$true;$info.RedirectStandardOutput=$true;$info.RedirectStandardError=$true
$info.Arguments="--protocol=tcp --host=127.0.0.1 --port=$port --user=$user --connect-timeout=5 --batch --skip-column-names"
$info.EnvironmentVariables['MYSQL_PWD']=[string]$settings['db.password']
$process=$null
try{
    $process=[Diagnostics.Process]::Start($info)
    $stdout=$process.StandardOutput.ReadToEndAsync();$stderr=$process.StandardError.ReadToEndAsync()
    # Matches the package's Create schema serphydose action. This preserves an existing schema.
    $process.StandardInput.WriteLine("CREATE DATABASE IF NOT EXISTS serphydose CHARACTER SET = 'utf8' COLLATE = 'utf8_general_ci';")
    $process.StandardInput.WriteLine("SELECT SCHEMA_NAME FROM INFORMATION_SCHEMA.SCHEMATA WHERE SCHEMA_NAME='serphydose';")
    $process.StandardInput.Close()
    if(-not $process.WaitForExit(30000)){$process.Kill();throw 'DoseWatch database schema preparation timed out.'}
    if($process.ExitCode -ne 0){throw 'DoseWatch schema preparation failed. Check the response-file database login and local MariaDB service.'}
    if($stdout.GetAwaiter().GetResult().Trim() -ne 'serphydose'){throw 'MariaDB did not confirm the DoseWatch schema.'}
    Write-Output 'DoseWatch database schema is present; vendor charset/collation used when creating a new schema.'
}finally{
    $info.EnvironmentVariables.Remove('MYSQL_PWD')
    $settings.Clear()
    if($process){$process.Dispose()}
}
