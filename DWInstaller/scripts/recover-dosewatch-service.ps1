param([string]$InstallRoot='C:\SerphyDose')
$ErrorActionPreference='Stop'
$InstallRoot=[IO.Path]::GetFullPath($InstallRoot).TrimEnd('\')
$java=Join-Path $InstallRoot 'JDK\bin\java.exe'
$wrapper=Join-Path $InstallRoot 'servers\DWWildFly\bin\service\GE-DoseWatch-wildfly-service.exe'
function Is-DwJava($p){
    return $p -and $p.Name -eq 'java.exe' -and $p.ExecutablePath -ieq $java -and
        $p.CommandLine -match '-DSERVICE_NAME=GE_DoseWatch(?:\s|$)' -and $p.CommandLine -match 'DWWildFly|DWWILD~1'
}
$captured=@(Get-CimInstance Win32_Process | Where-Object {Is-DwJava $_} | Select-Object ProcessId,CreationDate)
Write-Output ('Captured '+$captured.Count+' verified DoseWatch server identities.')
$service=Get-CimInstance Win32_Service -Filter "Name='GE_DoseWatch'"
if(-not $service -or $service.PathName -notlike ('*'+$wrapper+'*')){throw 'DoseWatch service path does not match this installation.'}
$wrapperIdentity=Get-CimInstance Win32_Process -Filter "ProcessId=$($service.ProcessId)" -ErrorAction SilentlyContinue
$controller=Get-Service GE_DoseWatch
# End only the captured DW Java instances, including stale instances outside SCM.
foreach($identity in $captured){
    $current=Get-CimInstance Win32_Process -Filter "ProcessId=$($identity.ProcessId)" -ErrorAction SilentlyContinue
    if((Is-DwJava $current) -and $current.CreationDate -eq $identity.CreationDate){
        Stop-Process -Id $current.ProcessId -Force
        Write-Output ('Ended captured DoseWatch server PID '+$current.ProcessId)
    }
}
$controller.Refresh()
if($controller.Status -eq 'Running'){$controller.Stop()}
try{$controller.WaitForStatus('Stopped',[TimeSpan]::FromSeconds(20))}catch{
    $state=Get-CimInstance Win32_Service -Filter "Name='GE_DoseWatch'"
    $current=if($state.ProcessId -gt 0){Get-CimInstance Win32_Process -Filter "ProcessId=$($state.ProcessId)" -ErrorAction SilentlyContinue}else{$null}
    if($state.State -ne 'Stop Pending' -or -not $wrapperIdentity -or -not $current -or
       $current.ProcessId -ne $wrapperIdentity.ProcessId -or $current.CreationDate -ne $wrapperIdentity.CreationDate -or
       $current.ExecutablePath -ine $wrapper){throw 'DoseWatch service could not be stopped with verified process ownership.'}
    Stop-Process -Id $current.ProcessId -Force
    $controller.WaitForStatus('Stopped',[TimeSpan]::FromSeconds(20))
}
Start-Service GE_DoseWatch
Write-Output 'DoseWatch service restarted. Application and database data were retained.'
