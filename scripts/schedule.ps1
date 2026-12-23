param([ValidateSet("install","status","run","disable","remove")]$Action="status")
$ErrorActionPreference="Stop"
$name="CampusBot-Adv-Daily"
$root=Split-Path $PSScriptRoot
switch ($Action) {
    install {
        $python=(Resolve-Path "$root\.venv\Scripts\python.exe").Path
        $job=New-ScheduledTaskAction -Execute $python -Argument "-m scripts.refresh run" -WorkingDirectory $root
        $trigger=New-ScheduledTaskTrigger -Daily -At "04:00"
        $settings=New-ScheduledTaskSettingsSet -StartWhenAvailable -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Hours 2) -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
        $principal=New-ScheduledTaskPrincipal -UserId ([Security.Principal.WindowsIdentity]::GetCurrent().Name) -LogonType Interactive -RunLevel Limited
        Register-ScheduledTask -TaskName $name -Action $job -Trigger $trigger -Settings $settings -Principal $principal -Force | Out-Null
    }
    run { Start-ScheduledTask -TaskName $name }
    disable { Disable-ScheduledTask -TaskName $name | Out-Null }
    remove { Unregister-ScheduledTask -TaskName $name -Confirm:$false; return }
}
Get-ScheduledTaskInfo -TaskName $name | Select-Object NextRunTime,LastRunTime,LastTaskResult
