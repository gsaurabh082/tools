param($c, [string]$Action)
$ErrorActionPreference = 'Stop'
$checks = [Collections.Generic.List[object]]::new()
$report = @{title=$Action;checks=$checks;files=@();changes=@();applied_files=@();identities=@()}
function Check([string]$Name,[string]$Status,[string]$Detail) { $checks.Add(@{name=$Name;status=$Status;detail=$Detail}) }
function Port-Open([string]$HostName,[int]$Port) {
    $tcp=[Net.Sockets.TcpClient]::new()
    try { $pending=$tcp.BeginConnect($HostName,$Port,$null,$null); if(-not $pending.AsyncWaitHandle.WaitOne(1200)){return $false}; $tcp.EndConnect($pending); return $true } catch {return $false} finally {$tcp.Dispose()}
}
function Ordinary-Path([string]$Path) {
    $full=[IO.Path]::GetFullPath($Path).TrimEnd('\')
    if($full -notmatch '^[A-Za-z]:\\.+' -or $full -match '^[A-Za-z]:\\(?:Windows|Users|Program Files(?: \(x86\))?|ProgramData)(?:\\|$)'){throw 'Use an ordinary product or staging path.'}
    $part=$full
    while($part -and $part.Length -gt 3){
        if((Test-Path -LiteralPath $part) -and ((Get-Item -LiteralPath $part -Force).Attributes -band [IO.FileAttributes]::ReparsePoint)){throw 'Product and staging paths cannot traverse junctions or symbolic links.'}
        $part=Split-Path -Parent $part
    }
    return $full
}
function Token([string]$Text){
    $sha=[Security.Cryptography.SHA256]::Create()
    try{return ([BitConverter]::ToString($sha.ComputeHash([Text.Encoding]::UTF8.GetBytes($Text)))).Replace('-','').ToLowerInvariant()}finally{$sha.Dispose()}
}
function Backup-File([string]$Path){
    $backup=$Path+'.dw-backup-'+[DateTime]::UtcNow.ToString('yyyyMMddHHmmss')+'-'+[guid]::NewGuid().ToString('N').Substring(0,6)
    Copy-Item -LiteralPath $Path -Destination $backup -ErrorAction Stop
    $report.backup_file=$backup
    if(-not $report.ContainsKey('backups')){$report.backups=@()}
    $report.backups+=@{original=$Path;backup=$backup}
    return $backup
}
function Emit-Report {
    Write-Output '[DWSTEP:report] Review the manual workflow results'
    Write-Output ('[DWMANUAL]'+($report | ConvertTo-Json -Depth 15 -Compress))
}
function Read-InstallerDiagnostics {
    $transferRoot=Join-Path $env:ProgramData 'DoseWatchVmTools\Transfers'
    $report.utility_transfers=@()
    if(Test-Path -LiteralPath $transferRoot){
        foreach($folder in @(Get-ChildItem -LiteralPath $transferRoot -Directory -ErrorAction SilentlyContinue | Sort-Object LastWriteTime -Descending | Select-Object -First 3)){
            if($folder.Attributes -band [IO.FileAttributes]::ReparsePoint){continue}
            $report.utility_transfers+=@(Get-ChildItem -LiteralPath $folder.FullName -File -ErrorAction SilentlyContinue | Select-Object Name,Length,LastWriteTime)
        }
    }
    $report.installer_processes=@(Get-CimInstance Win32_Process -ErrorAction SilentlyContinue | Where-Object {$_.Name -match '^(DW_windows.*\.exe|uninstall\.exe|msiexec\.exe|i4j.*\.exe)$' -or ($_.Name -eq 'java.exe' -and $_.ExecutablePath -like ($c.install_root+'\*'))} | Select-Object Name,ProcessId,CreationDate,ExecutablePath)
    $report.installer_tasks=@(Get-ScheduledTask -ErrorAction SilentlyContinue | Where-Object {$_.TaskName -like 'DWInstall-*'} | Select-Object TaskName,State)
    $tempBase=Join-Path ([Environment]::GetFolderPath('LocalApplicationData')) 'Temp'
    $roots=@($env:TEMP,$tempBase,(Join-Path $env:SystemRoot 'Temp'),(Join-Path $c.install_root 'install'),(Join-Path $c.install_root 'log'),(Join-Path $c.install_root 'servers\DWWildFly\standalone\log'),(Join-Path $c.install_root 'servers\SLWildFly\standalone\log'))
    if(Test-Path -LiteralPath $tempBase){$roots+=@(Get-ChildItem -LiteralPath $tempBase -Directory -ErrorAction SilentlyContinue | Where-Object {$_.Name -match '^\d+$'} | Select-Object -First 8 | Select-Object -ExpandProperty FullName)}
    $candidates=@()
    foreach($root in @($roots | Select-Object -Unique)){
        if(Test-Path -LiteralPath $root){$candidates+=@(Get-ChildItem -LiteralPath $root -File -ErrorAction SilentlyContinue | Where-Object {$_.Name -match '^(i4j_log.*|install4jError.*|installerLog\.log|installError\.log|installLog\.log|error\.log|server\.log|DoseWatch\.log|SerphyLink\.log)$' -and $_.LastWriteTime -gt (Get-Date).AddDays(-2)})}
    }
    $saved=Join-Path $c.staging_dir 'Diagnostics'
    if(Test-Path -LiteralPath $saved){$candidates+=@(Get-ChildItem -LiteralPath $saved -File -Recurse -Depth 3 -ErrorAction SilentlyContinue | Where-Object {$_.Name -match '^[a-f0-9]{12}-(i4j_log.*|install4jError.*|installerLog\.log)$'})}
    foreach($file in @($candidates | Sort-Object FullName -Unique | Sort-Object LastWriteTime -Descending | Select-Object -First 8)){
        $tail=(Get-Content -LiteralPath $file.FullName -Tail 90 -ErrorAction SilentlyContinue) -join "`r`n"
        if($tail.Length -gt 18000){$tail=$tail.Substring($tail.Length-18000)}
        $report.files+=@{name=$file.Name;kind='text';content=$tail;path=$file.FullName;modified=$file.LastWriteTime.ToString('o')}
    }
    foreach($server in @('DWWildFly','SLWildFly')){
        $deployments=Join-Path $c.install_root "servers\$server\standalone\deployments"
        if(-not (Test-Path -LiteralPath $deployments)){continue}
        foreach($file in @(Get-ChildItem -LiteralPath $deployments -File -ErrorAction SilentlyContinue | Where-Object {$_.Name -match '\.(failed|deployed|isdeploying)$'} | Select-Object -First 3)){
            $tail=if($file.Length -gt 0){[IO.File]::ReadAllText($file.FullName)}else{''}
            if($tail.Length -gt 18000){$tail=$tail.Substring($tail.Length-18000)}
            $report.files+=@{name=($server+'-'+$file.Name);kind='text';content=$tail;path=$file.FullName;modified=$file.LastWriteTime.ToString('o')}
        }
    }
    Check 'Current installer activity' $(if($report.installer_processes.Count -or @($report.installer_tasks | Where-Object State -eq 'Running').Count){'warning'}else{'pass'}) "$($report.installer_processes.Count) installer/MSI processes; $($report.files.Count) recent vendor log tails collected read-only."
}
Write-Output "[DWSTEP:inspect] $Action on $env:COMPUTERNAME"
try {
    if($Action -eq 'readiness'){
        $os=Get-CimInstance Win32_OperatingSystem
        $cpu=@(Get-CimInstance Win32_Processor)
        $adapters=@(Get-CimInstance Win32_NetworkAdapterConfiguration | Where-Object IPEnabled)
        $release=(Get-ItemProperty 'HKLM:\SOFTWARE\Microsoft\NET Framework Setup\NDP\v4\Full' -ErrorAction SilentlyContinue).Release
        $installation=(Get-ItemProperty 'HKLM:\SOFTWARE\Microsoft\Windows NT\CurrentVersion').InstallationType
        $activated=@(Get-CimInstance SoftwareLicensingProduct -Filter 'PartialProductKey IS NOT NULL' -ErrorAction SilentlyContinue | Where-Object { $_.Name -like 'Windows*' -and $_.LicenseStatus -eq 1 }).Count -gt 0
        $source=(& w32tm.exe /query /source 2>&1 | Out-String).Trim()
        $timeOK=$LASTEXITCODE -eq 0 -and $source -notmatch 'Local CMOS|Free-running|error|not started'
        $disks=@(Get-CimInstance Win32_LogicalDisk -Filter 'DriveType=3' | ForEach-Object {@{drive=$_.DeviceID;size_gb=[math]::Round($_.Size/1GB,1);free_gb=[math]::Round($_.FreeSpace/1GB,1)}})
        $speeds=@(Get-CimInstance Win32_NetworkAdapter | Where-Object {$_.NetConnectionStatus -eq 2 -and $_.Speed} | ForEach-Object {[double]$_.Speed/1000000})
        $report.facts=@{os=$os.Caption;build=[int]$os.BuildNumber;bits=$(if($os.OSArchitecture -match '64'){64}else{32});
            gui=$installation -eq 'Server';cpus=[int](($cpu | Measure-Object NumberOfLogicalProcessors -Sum).Sum);mhz=[int](($cpu | Measure-Object MaxClockSpeed -Maximum).Maximum);
            ram_gb=[math]::Round($os.TotalVisibleMemorySize/1MB,1);locale=(Get-Culture).Name;system_locale=(Get-WinSystemLocale).Name;
            dotnet=[bool]($release -ge 378389);activated=$activated;dhcp=[bool](@($adapters | Where-Object DHCPEnabled).Count);
            timezone=(Get-TimeZone).Id;utc=[DateTime]::UtcNow.ToString('o');time_source=$source;time_synced=$timeOK;
            link_mbps=[int](($speeds | Measure-Object -Maximum).Maximum);disks=$disks;
            pending_reboot=[bool]((Test-Path 'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Component Based Servicing\RebootPending') -or (Test-Path 'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\WindowsUpdate\Auto Update\RebootRequired'))}
        $report.facts.winget_present=[bool](Get-Command winget.exe -ErrorAction SilentlyContinue)
        $report.facts.rdp_sessions=(& "$env:SystemRoot\System32\quser.exe" 2>&1 | Out-String).Trim()
        Read-InstallerDiagnostics
        Check 'Optional utility installer' $(if($report.facts.winget_present){'pass'}else{'warning'}) $(if($report.facts.winget_present){'WinGet is available for this account.'}else{'WinGet is unavailable. Utilities need App Installer/WinGet or verified standalone setup files.'})
        $ports=if($c.role -eq 'database'){@(3306,8500,8501)}elseif($c.role -like 'link-*'){@(9080,9081,2001,2002,2003,2009,61616)}elseif($c.role -like 'core-*'){@(8080,8081,6080,61617)}else{@(3306,8080,9080,2001,2009,6080,61617)}
        foreach($port in $ports){
            $listeners=@(Get-NetTCPConnection -State Listen -LocalPort $port -ErrorAction SilentlyContinue)
            $owners=@($listeners | ForEach-Object { $p=Get-Process -Id $_.OwningProcess -ErrorAction SilentlyContinue; "$($_.OwningProcess) $($p.ProcessName)" }) | Select-Object -Unique
            Check "Port $port before install" $(if($listeners.Count){'warning'}else{'pass'}) $(if($listeners.Count){'Already listening: '+($owners -join ', ')+'. Verify whether this is an existing DW service or a conflict.'}else{'Available locally. Network/firewall reachability requires separate checks.'})
        }
        $firewall=@(Get-NetFirewallProfile -ErrorAction SilentlyContinue | Where-Object Enabled | Select-Object -ExpandProperty Name)
        Check 'Firewall review' 'warning' ('Enabled profiles: '+($firewall -join ', ')+'. Verify only the role-specific required rules with site IT.')
    }
    elseif($Action -eq 'diagnostics'){
        Save-DwDiagnostics $true
        return
    }
    elseif($Action -eq 'checksengine'){
        $stage=Ordinary-Path $c.staging_dir
        $folder=if($c.checks_engine_dir){Ordinary-Path $c.checks_engine_dir}else{$stage}
        if($c.zip_url){
            $folder=Join-Path $stage ('ChecksEngine-'+[guid]::NewGuid().ToString('N'))
            New-Item -ItemType Directory -Path $folder -Force | Out-Null
            $zip=Join-Path $folder 'checks-engine.zip'
            [Net.ServicePointManager]::SecurityProtocol=[Net.SecurityProtocolType]::Tls12
            Invoke-WebRequest -Uri $c.zip_url -OutFile $zip -UseBasicParsing -TimeoutSec 300
            if((Get-FileHash -LiteralPath $zip -Algorithm MD5).Hash -ine $c.package_md5){throw 'Checks Engine MD5 did not match; nothing was executed.'}
            Add-Type -AssemblyName System.IO.Compression.FileSystem
            $archive=[IO.Compression.ZipFile]::OpenRead($zip)
            try{
                foreach($entry in $archive.Entries){
                    $target=[IO.Path]::GetFullPath((Join-Path $folder $entry.FullName))
                    if(-not $target.StartsWith($folder+'\',[StringComparison]::OrdinalIgnoreCase) -or $entry.FullName.Contains(':')){throw 'Unsafe path in Checks Engine ZIP.'}
                }
            }finally{$archive.Dispose()}
            Expand-Archive -LiteralPath $zip -DestinationPath $folder
        }
        if(-not (Test-Path -LiteralPath $folder -PathType Container)){throw 'Checks Engine folder was not found. Supply its extracted directory or HTTPS ZIP and MD5.'}
        $scripts=@(Get-ChildItem -LiteralPath $folder -Filter 'checks-engine.bat' -File -Recurse -Depth 5 -ErrorAction Stop)
        if($scripts.Count -ne 1){throw "Expected exactly one checks-engine.bat; found $($scripts.Count). Supply its specific package directory."}
        $bat=$scripts[0]; $null=Ordinary-Path $bat.FullName
        # The vendor BAT forks a RunAs PowerShell with -NoExit and can show WinForms prompts.
        # Use that package's verified entry point in the active RDP session, and track the child to completion.
        $main=Join-Path $bat.DirectoryName 'main\prechecks-main.ps1'
        if(-not (Test-Path -LiteralPath $main -PathType Leaf)){throw 'This Checks Engine package layout is unsupported; main/prechecks-main.ps1 was not found.'}
        $before=Get-Date;$started=$before
        $runner=Join-Path $folder ('run-checks-'+[guid]::NewGuid().ToString('N')+'.ps1')
        $marker=$runner+'.exit';$task='DWChecks-'+[guid]::NewGuid().ToString('N')
        $engineArguments='-NoProfile -ExecutionPolicy Bypass -File "'+$main+'" "'+$bat.DirectoryName+'"'
        $wrapper=@"
`$ErrorActionPreference='Stop'
try {
    `$p=Start-Process -FilePath '$env:SystemRoot\System32\WindowsPowerShell\v1.0\powershell.exe' -ArgumentList $(Quote-PS $engineArguments) -WorkingDirectory $(Quote-PS $bat.DirectoryName) -PassThru
    if(-not `$p.WaitForExit(1500000)){ & '$env:SystemRoot\System32\taskkill.exe' /PID `$p.Id /T /F | Out-Null; throw 'Checks Engine timed out.' }
    `$p.Refresh()
    Set-Content -LiteralPath $(Quote-PS $marker) -Value `$p.ExitCode
} catch { Set-Content -LiteralPath $(Quote-PS $marker) -Value 1 }
"@
        [IO.File]::WriteAllText($runner,$wrapper,[Text.UTF8Encoding]::new($false))
        $runAs=$c.username;if($runAs.StartsWith('.\')){$runAs=$env:COMPUTERNAME+'\'+$runAs.Substring(2)}
        try{Invoke-InteractiveTask $task $runner $marker $runAs $bat.DirectoryName}
        catch{Check 'Checks Engine session' 'fail' $_.Exception.Message}
        finally{Stop-ScheduledTask -TaskName $task -ErrorAction SilentlyContinue;Unregister-ScheduledTask -TaskName $task -Confirm:$false -ErrorAction SilentlyContinue}
        foreach($file in @(Get-ChildItem -LiteralPath $folder -Filter '*.html' -File -Recurse -Depth 6 | Where-Object {$_.LastWriteTime -ge $before.AddSeconds(-2)} | Select-Object -First 2)){
            if($file.Length -le 160000){$report.files+=@{name=$file.Name;kind='html';content=[IO.File]::ReadAllText($file.FullName)}}
        }
        $exitCode=if(Test-Path -LiteralPath $marker){[int](Get-Content -LiteralPath $marker -Raw)}else{1}
        $report.engine_exit_code=$exitCode;$report.report_dir=$folder
        Check 'Checks Engine process' $(if($exitCode -eq 0){'pass'}else{'fail'}) "Exit code $exitCode. Review individual results; process completion alone is not acceptance."
        Check 'Fresh HTML reports' $(if($report.files.Count){'pass'}else{'warning'}) "$($report.files.Count) fresh reports imported. Large reports and full logs remain in $folder."
        $xmlReport=Join-Path $bat.DirectoryName 'main\PreCheck.xml'
        if((Test-Path -LiteralPath $xmlReport) -and (Get-Item -LiteralPath $xmlReport).LastWriteTime -ge $before.AddSeconds(-2)){
            $results=[xml]::new();$results.XmlResolver=$null;$results.Load($xmlReport)
            foreach($case in @($results.SelectNodes('//test-case') | Select-Object -First 100)){
                $state=switch -Regex ($case.GetAttribute('result')){'^(PASS|SUCCESS)'{'pass';break}'^(FAIL|ERROR)'{'fail';break}default{'warning'}}
                Check $case.GetAttribute('name') $state ('Vendor result: '+$case.GetAttribute('result')+'. Review its log and applicability.')
            }
        }else{Check 'Completed vendor results' 'fail' 'A fresh PreCheck.xml was not found; completion is unverified.'}
    }
    elseif($Action -eq 'audit'){
        $root=Ordinary-Path $c.install_root
        $isCore=$c.role -like 'core-*' -or $c.role -eq 'single'
        $isLink=$c.role -like 'link-*' -or $c.role -eq 'single'
        foreach($component in @(@{on=$isCore;label='DoseWatch service';names=@('GE_DoseWatch','WildFlyDW')},@{on=$isLink;label='DataLink service';names=@('GE_DataLink','WildFlySL')},@{on=$c.role -in @('single','database');label='Database service';names=@('MariaDB','GE Dose DB','mysql56')})){
            if(-not $component.on){continue}
            $found=@(Get-Service -Name $component.names -ErrorAction SilentlyContinue)
            Check $component.label $(if($found.Count -and @($found | Where-Object Status -eq 'Running').Count){'pass'}else{'fail'}) $(if($found.Count){($found | ForEach-Object {"$($_.Name): $($_.Status)"}) -join ', '}else{'Expected product service was not found.'})
        }
        if($c.role -in @('single','database')){Check 'Database TCP listener' $(if(Port-Open 'localhost' $c.db_port){'pass'}else{'fail'}) "Local database port $($c.db_port)"}
        $plans=@();$hashInput='';$serviceNames=@()
        foreach($kind in @('core','link')){
            if(($kind -eq 'core' -and -not $isCore) -or ($kind -eq 'link' -and -not $isLink)){continue}
            $wildfly=if($kind -eq 'core'){'DWWildFly'}else{'SLWildFly'}
            $path=Ordinary-Path (Join-Path $root "servers\$wildfly\standalone\configuration\standalone.xml")
            if(-not (Test-Path -LiteralPath $path)){Check "$kind configuration" 'fail' 'standalone.xml was not found';continue}
            $raw=[IO.File]::ReadAllText($path)
            $xml=[xml]::new();$xml.PreserveWhitespace=$true;$xml.XmlResolver=$null;$xml.LoadXml($raw)
            $beforeId=$xml.SelectSingleNode("/*[local-name()='server']/*[local-name()='system-properties']/*[local-name()='property' and @name='jms.client.id']")
            $beforeName=$xml.SelectSingleNode("/*[local-name()='server']/*[local-name()='system-properties']/*[local-name()='property' and @name='jms.client.name']")
            $actualId=if($beforeId){$beforeId.GetAttribute('value')}else{''}
            $actualName=if($beforeName){$beforeName.GetAttribute('value')}else{''}
            $slave=$c.role -like '*-slave';$expected=$slave.ToString().ToLowerInvariant()
            $setting=$xml.SelectNodes("//*[local-name()='simple' and @name='java:/resource/slaveServer']")
            if($setting.Count -ne 1){Check "$kind role setting" 'fail' 'Expected exactly one slaveServer setting; review this configuration manually.';continue}
            $changes=@()
            if($setting[0].GetAttribute('value') -ne $expected){$changes+=@{setting='slaveServer';before=$setting[0].GetAttribute('value');after=$expected};$setting[0].SetAttribute('value',$expected)}
            if($slave){
                $siblings=@($c.peers | Where-Object {$_.role -eq $c.role} | Sort-Object host)
                $index=1;for($i=0;$i -lt $siblings.Count;$i++){if($siblings[$i].host -ieq $c.host){$index=$i+1}}
                $props=@{'jms.client.id'=$(if($kind -eq 'core'){"DoseWatch$index"}else{"DataLink$index"})}
                if($kind -eq 'core'){$props['jms.client.name']="dose-application$index"}
                $container=$xml.SelectNodes("/*[local-name()='server']/*[local-name()='system-properties']")
                if($container.Count -ne 1){Check "$kind JMS properties" 'fail' 'Expected one system-properties element; no changes proposed for this file.';continue}
                foreach($key in @($props.Keys | Sort-Object)){
                    $nodes=$container[0].SelectNodes("*[local-name()='property' and @name='$key']")
                    if($nodes.Count -gt 1){throw 'Duplicate JMS property; repair the configuration manually.'}
                    $old=if($nodes.Count){$nodes[0].GetAttribute('value')}else{''}
                    if($old -ne $props[$key]){
                        $changes+=@{setting=$key;before=$old;after=$props[$key]}
                        if($nodes.Count){$nodes[0].SetAttribute('value',$props[$key])}else{$node=$xml.CreateElement('property',$container[0].NamespaceURI);$node.SetAttribute('name',$key);$node.SetAttribute('value',$props[$key]);$null=$container[0].AppendChild($node)}
                    }
                }
            }
            $hashInput+=$path+(Token $raw)+($changes | ConvertTo-Json -Compress)
            $afterId=$xml.SelectSingleNode("/*[local-name()='server']/*[local-name()='system-properties']/*[local-name()='property' and @name='jms.client.id']")
            $afterName=$xml.SelectSingleNode("/*[local-name()='server']/*[local-name()='system-properties']/*[local-name()='property' and @name='jms.client.name']")
            $report.identities+=@{kind=$kind;client_id=$actualId;client_name=$actualName;proposed_id=$(if($afterId){$afterId.GetAttribute('value')}else{''});proposed_name=$(if($afterName){$afterName.GetAttribute('value')}else{''})}
            $plans+=@{path=$path;xml=$xml;changes=$changes;raw=$raw;service=$(if($kind -eq 'core'){'GE_DoseWatch'}else{'GE_DataLink'})}
            foreach($change in $changes){$report.changes+=@{path=$path;setting=$change.setting;before=$change.before;after=$change.after}}
            Check "$kind configuration" $(if($changes.Count){'warning'}else{'pass'}) "$($changes.Count) proposed corrections; expected slaveServer=$expected."
        }
        $report.plan_token=Token $hashInput
        $master=@($c.peers | Where-Object role -eq 'core-master' | Select-Object -First 1)
        $db=@($c.peers | Where-Object role -eq 'database' | Select-Object -First 1)
        if($master.Count -and $c.role -ne 'core-master' -and $c.role -ne 'database'){
            Check 'ESB to master core' $(if(Port-Open $master[0].host 61617){'pass'}else{'fail'}) "$($master[0].host):61617"
        }
        if($db.Count -and ($isCore -or $isLink)){
            Check 'Database network access' $(if(Port-Open $db[0].host $c.db_port){'pass'}else{'fail'}) "$($db[0].host):$($c.db_port)"
            if($c.noise_score -and $isCore){foreach($port in @(8500,8501)){Check "GE Media $port" $(if(Port-Open $db[0].host $port){'pass'}else{'fail'}) "$($db[0].host):$port"}}
        }
        foreach($web in @(@{enabled=$isCore;port=$c.dw_port;path='DoseWatch'},@{enabled=$isLink;port=$c.dl_port;path='SerphyLink'})){
            if(-not $web.enabled){continue}
            $webHost=if($c.https){$c.host}else{'localhost'}
            $url="$(if($c.https){'https'}else{'http'})://${webHost}:$($web.port)/$($web.path)/"
            try{$r=Invoke-WebRequest -Uri $url -UseBasicParsing -TimeoutSec 8;Check $web.path 'pass' "HTTP $($r.StatusCode)"}catch{Check $web.path 'fail' 'Application did not return a successful HTTP response; inspect its service and logs.'}
        }
        if($c.apply){
            if($report.plan_token -cne $c.plan_token){throw 'Configuration changed since preview. Run the audit again before applying.'}
            if(@($checks | Where-Object status -eq 'fail' | Where-Object {$_.name -like '*configuration' -or $_.name -like '*role setting' -or $_.name -like '*JMS properties'}).Count){throw 'Resolve structural configuration failures before applying.'}
            foreach($plan in $plans){
                if(-not $plan.changes.Count){continue}
                $backup=Backup-File $plan.path
                $service=Get-Service -Name $plan.service -ErrorAction Stop
                $wasRunning=$service.Status -eq 'Running'
                if($wasRunning){Stop-Service -Name $service.Name -NoWait -ErrorAction Stop;$service.WaitForStatus('Stopped',[TimeSpan]::FromSeconds(60))}
                try{$plan.xml.Save($plan.path);$report.applied_files+=@($plan.path)}catch{Copy-Item -LiteralPath $backup -Destination $plan.path -Force;throw}
                finally{if($wasRunning){Start-Service -Name $service.Name -ErrorAction Stop;(Get-Service $service.Name).WaitForStatus('Running',[TimeSpan]::FromSeconds(60))}}
            }
            $report.applied=$true
            Check 'Applied configuration' 'pass' 'Files were backed up beside the originals. Re-run the audit to verify application readiness.'
        }
    }
    elseif($Action -eq 'dbconfig'){
        $path=Ordinary-Path $c.my_ini
        if(-not (Test-Path -LiteralPath $path -PathType Leaf)){throw 'my.ini was not found; select the actual database configuration file.'}
        $raw=[IO.File]::ReadAllText($path)
        $section=[regex]::Match($raw,'(?ims)^\s*\[mysqld\][^\r\n]*\r?\n(?<body>.*?)(?=^\s*\[|\z)')
        if(-not $section.Success){throw 'Expected a mysqld section in my.ini.'}
        $values=[regex]::Matches($section.Groups['body'].Value,'(?im)^\s*max_connections\s*=\s*(\d+)\s*(?:[#;].*)?$')
        if($values.Count -gt 1){throw 'Duplicate max_connections settings require manual review.'}
        $cores=[int]$c.core_servers;$links=[int]$c.link_servers
        $formula=($cores+$links)*32
        $suggested=if(($cores+$links) -gt 2){[math]::Max(250,$formula)}elseif(@($c.peers | Where-Object role -ne 'single').Count){[math]::Max(250,$formula)}else{[math]::Max(151,$formula)}
        $desired=if($c.max_connections){[int]$c.max_connections}else{$suggested}
        if($desired -lt $formula){throw "Requested max_connections is below the manual formula ($formula)."}
        $current=if($values.Count){[int]$values[0].Groups[1].Value}else{151}
        $report.changes=@(@{path=$path;setting='max_connections';before=$current;after=$desired})
        $report.plan_token=Token ($path+$raw+"|$desired")
        Check 'Connection sizing' $(if($current -ge $formula){'pass'}else{'warning'}) "Configured=$current; formula=($cores Core/UI + $links DataLink)*32=$formula; suggested=$suggested. Review workload and memory before changing."
        $mysql=if($c.mysql_path){[string]$c.mysql_path}else{ @(Get-ChildItem -LiteralPath $c.install_root -Filter mysql.exe -File -Recurse -Depth 5 -ErrorAction SilentlyContinue | Select-Object -First 1 | Select-Object -ExpandProperty FullName)[0] }
        if($mysql -and (Test-Path -LiteralPath $mysql -PathType Leaf)){
            $psi=[Diagnostics.ProcessStartInfo]::new();$psi.FileName=$mysql;$psi.UseShellExecute=$false;$psi.CreateNoWindow=$true;$psi.RedirectStandardOutput=$true;$psi.RedirectStandardError=$true
            $psi.Arguments="--protocol=tcp --host=127.0.0.1 --port=$($c.db_port) --user=$($c.db_user) --connect-timeout=5 --batch --skip-column-names --execute=""SHOW VARIABLES LIKE 'max_connections';"""
            $psi.EnvironmentVariables['MYSQL_PWD']=[string]$c.db_password
            $p=[Diagnostics.Process]::Start($psi)
            try{if(-not $p.WaitForExit(10000)){$p.Kill();Check 'Live database value' 'warning' 'Read-only query timed out'}elseif($p.ExitCode -eq 0){Check 'Live database value' 'pass' ($p.StandardOutput.ReadToEnd().Trim())}else{Check 'Live database value' 'warning' 'Read-only query failed; check the selected database login.'}}finally{$psi.EnvironmentVariables.Remove('MYSQL_PWD');$p.Dispose()}
        }else{Check 'Live database value' 'warning' 'mysql.exe not found. Set its path to query the running server.'}
        if($c.apply){
            if($report.plan_token -cne $c.plan_token){throw 'my.ini changed since preview. Preview it again.'}
            $backup=Backup-File $path
            $body=$section.Groups['body'].Value
            if($values.Count){$body=[regex]::Replace($body,'(?im)^\s*max_connections\s*=\s*\d+\s*(?:[#;].*)?$',"max_connections=$desired")}else{$body="max_connections=$desired`r`n"+$body}
            $start=$section.Groups['body'].Index;$length=$section.Groups['body'].Length
            try{[IO.File]::WriteAllText($path,$raw.Substring(0,$start)+$body+$raw.Substring($start+$length),[Text.UTF8Encoding]::new($false))}catch{Copy-Item -LiteralPath $backup -Destination $path -Force;throw}
            $report.applied=$true
            Check 'Database restart required' 'warning' 'my.ini saved with a backup. Coordinate downtime and use the database-first reboot action to activate it.'
        }
    }
    elseif($Action -eq 'manualentry'){
        $service=@(Get-Service | Where-Object {$_.Name -in @('GE_Manual_Entry','GE Manual Entry') -or $_.DisplayName -eq 'GE Manual Entry'})
        if($service.Count -ne 1){throw 'Expected one installed GE Manual Entry service.'}
        if($c.delayed_start){
            & "$env:SystemRoot\System32\sc.exe" config $service[0].Name start= delayed-auto | Out-Null
            if($LASTEXITCODE -ne 0){throw 'Could not set Manual Entry delayed automatic startup.'}
        }
        Start-Service -Name $service[0].Name -ErrorAction Stop
        (Get-Service $service[0].Name).WaitForStatus('Running',[TimeSpan]::FromSeconds(45))
        Check 'Manual Entry service' 'pass' 'Service is running.'
        try{$r=Invoke-WebRequest -Uri "http://localhost:$($c.manual_entry_port)/manualentry" -UseBasicParsing -TimeoutSec 15;Check 'Manual Entry web page' 'pass' "HTTP $($r.StatusCode)"}catch{Check 'Manual Entry web page' 'warning' 'Service is running but the web page is not ready. Recheck startup logs and the configured port.'}
        $report.manual_entry_port=$c.manual_entry_port
    }
    Emit-Report
    if(@($checks | Where-Object status -eq 'fail').Count){throw 'One or more checks failed. Review the report.'}
} catch {
    Check 'Workflow result' 'fail' $_.Exception.Message
    Emit-Report
    throw
}
