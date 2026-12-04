param([hashtable]$State,[string]$InstallRoot,[datetime]$Now=[datetime]::UtcNow,[int]$GraceSeconds=120)
$prefix=[IO.Path]::GetFullPath($InstallRoot).TrimEnd('\')+'\'
foreach($name in @('GE_DoseWatch','GE_DataLink')){
    $service=Get-CimInstance Win32_Service -Filter ("Name='"+$name+"'") -ErrorAction SilentlyContinue
    if(-not $service -or $service.State -ne 'Stop Pending'){$State.Remove($name);continue}
    if(-not $State.ContainsKey($name)){$State[$name]=$Now;continue}
    if(($Now-$State[$name]).TotalSeconds -lt $GraceSeconds){continue}
    $ownedId=[int]$service.ProcessId
    $owned=if($ownedId -gt 0){Get-CimInstance Win32_Process -Filter "ProcessId=$ownedId" -ErrorAction SilentlyContinue}else{$null}
    if(-not $owned -or -not $owned.ExecutablePath -or -not $owned.ExecutablePath.StartsWith($prefix,[StringComparison]::OrdinalIgnoreCase) -or $owned.Name -ieq 'svchost.exe'){
        throw "Service $name did not stop within $GraceSeconds seconds. Its process cannot be safely recovered automatically."
    }
    # Recheck ownership immediately before stopping; never act on a recycled PID.
    $current=Get-CimInstance Win32_Service -Filter ("Name='"+$name+"'") -ErrorAction Stop
    if($current.State -ne 'Stop Pending' -or [int]$current.ProcessId -ne $ownedId){$State.Remove($name);continue}
    Write-Output "Service $name stayed Stop Pending for $GraceSeconds seconds; ending its dedicated DoseWatch process (PID $ownedId)."
    # The wrapper can exit while its Java server keeps the port and Artemis lock.
    # Pin and recheck the exact product/service Java instances before ending them.
    $javaPath=Join-Path $InstallRoot 'JDK\bin\java.exe'
    $servicePattern='-DSERVICE_NAME='+[regex]::Escape($name)+'(?:\s|$)'
    $servers=@(Get-CimInstance Win32_Process -Filter "Name='java.exe'" -ErrorAction SilentlyContinue | Where-Object {
        $_.ExecutablePath -ieq $javaPath -and $_.CommandLine -match $servicePattern
    } | Select-Object ProcessId,CreationDate)
    foreach($identity in $servers){
        $server=Get-CimInstance Win32_Process -Filter "ProcessId=$($identity.ProcessId)" -ErrorAction SilentlyContinue
        if($server -and $server.CreationDate -eq $identity.CreationDate -and $server.ExecutablePath -ieq $javaPath -and $server.CommandLine -match $servicePattern){Stop-Process -Id $server.ProcessId -Force -ErrorAction Stop}
    }
    Stop-Process -Id $ownedId -Force -ErrorAction Stop
    (Get-Service -Name $name -ErrorAction Stop).WaitForStatus('Stopped',[TimeSpan]::FromSeconds(30))
    $State.Remove($name)
    Write-Output "Recovered $name stop; the vendor installer can continue its restart."
}
