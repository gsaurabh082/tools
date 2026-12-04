# Uses the prepared credential and remoteBlock from the core runner.
$utilitySession=$null
try {
    Write-Output '[DWSTEP:connect] Connecting for additional tool installation'
    try {
        $utilitySession=New-PSSession -ComputerName $cfg.host -Credential $credential -Authentication Negotiate -SessionOption $sessionOptions -ErrorAction Stop
    } catch {
        if($_.Exception.Message -notmatch '0x8009030e'){throw}
        Write-Output 'HTTP WinRM (5985) could not authenticate from this PC; retrying over HTTPS (5986).'
        $tls=New-PSSessionOption -OpenTimeout 15000 -OperationTimeout $operationTimeout -SkipCACheck -SkipCNCheck -SkipRevocationCheck
        $utilitySession=New-PSSession -ComputerName $cfg.host -UseSSL -Credential $credential -Authentication Negotiate -SessionOption $tls -ErrorAction Stop
    }
    $hasWinGet=Invoke-Command -Session $utilitySession -ScriptBlock {[bool](Get-Command winget.exe -ErrorAction SilentlyContinue)} -ErrorAction Stop
    if(-not $hasWinGet -and $cfg.standalone_packages){
        Write-Output '[DWSTEP:prepare] Preparing verified installer transfer'
        $transfer=Invoke-Command -Session $utilitySession -ScriptBlock {
            $folder=Join-Path $env:ProgramData ('DoseWatchVmTools\Transfers\'+[guid]::NewGuid().ToString('N'))
            $ancestor=$folder
            while($ancestor -and $ancestor.Length -gt 3){
                if((Test-Path -LiteralPath $ancestor) -and ((Get-Item -LiteralPath $ancestor -Force).Attributes -band [IO.FileAttributes]::ReparsePoint)){throw 'Utility transfer paths cannot traverse junctions or symbolic links.'}
                $ancestor=Split-Path -Parent $ancestor
            }
            New-Item -ItemType Directory -Path $folder -Force | Out-Null
            $acl=Get-Acl -LiteralPath $folder;$acl.SetAccessRuleProtection($true,$false)
            foreach($sidText in @('S-1-5-18','S-1-5-32-544')){
                $sid=[Security.Principal.SecurityIdentifier]::new($sidText)
                $acl.AddAccessRule([Security.AccessControl.FileSystemAccessRule]::new($sid,'FullControl','ContainerInherit,ObjectInherit','None','Allow'))
            }
            Set-Acl -LiteralPath $folder -AclObject $acl
            return $folder
        } -ErrorAction Stop
        foreach($entry in $cfg.standalone_packages.PSObject.Properties){
            $package=$entry.Value
            if(-not $package.server_file){continue}
            $suffix=if($package.kind -eq 'msi'){'.msi'}else{'.exe'}
            if($entry.Name -notin @('chrome','heidisql','notepadpp')){throw 'Unknown utility transfer.'}
            $destination=Join-Path $transfer ($entry.Name+$suffix)
            Write-Output "Transferring verified $($package.id) $($package.version) through WinRM."
            Copy-Item -LiteralPath $package.server_file -Destination $destination -ToSession $utilitySession -ErrorAction Stop
            Write-Output "Transferred $($package.id); its SHA256 will be checked again on the VM."
            $package | Add-Member -NotePropertyName staged_file -NotePropertyValue $destination -Force
            $package.PSObject.Properties.Remove('server_file')
        }
    }
    Invoke-Command -Session $utilitySession -ScriptBlock $remoteBlock -ArgumentList $cfg,$operation -ErrorAction Stop
} catch {
    Write-Output ('Utility action failed: '+$_.Exception.Message)
    exit 1
} finally {
    if($utilitySession){Remove-PSSession -Session $utilitySession -ErrorAction SilentlyContinue}
}
