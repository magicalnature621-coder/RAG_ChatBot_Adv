param([ValidateSet("install","status","run","disable","remove")]$Action="status")
$ErrorActionPreference="Stop"
$name="CampusBot-Adv-Daily"
$root=Split-Path $PSScriptRoot
switch ($Action) {
    install {
        $python=(Resolve-Path "$root\.venv\Scripts\python.exe").Path
        # Keep the existing task ID so upgrades replace the old trigger in place.
        $service=New-Object -ComObject Schedule.Service
        $service.Connect()
        $task=$service.NewTask(0)
        $task.RegistrationInfo.Description="Refresh CampusBot monthly on day 1 at 04:00 local time."
        $user=[Security.Principal.WindowsIdentity]::GetCurrent().Name
        $task.Principal.UserId=$user
        $task.Principal.LogonType=3 # Interactive token
        $task.Principal.RunLevel=0
        $task.Settings.StartWhenAvailable=$true
        $task.Settings.MultipleInstances=2 # Ignore new runs
        $task.Settings.ExecutionTimeLimit="PT2H"
        $task.Settings.DisallowStartIfOnBatteries=$false
        $task.Settings.StopIfGoingOnBatteries=$false
        $trigger=$task.Triggers.Create(4) # TASK_TRIGGER_MONTHLY
        $trigger.DaysOfMonth=1
        $trigger.MonthsOfYear=4095 # All twelve months
        $first=(Get-Date -Day 1 -Hour 4 -Minute 0 -Second 0 -Millisecond 0)
        if ($first -le (Get-Date)) { $first=$first.AddMonths(1) }
        $trigger.StartBoundary=$first.ToString("yyyy-MM-ddTHH:mm:ss")
        $job=$task.Actions.Create(0)
        $job.Path=$python
        $job.Arguments="-m scripts.refresh run"
        $job.WorkingDirectory=$root
        $service.GetFolder("\").RegisterTaskDefinition($name,$task,6,$user,$null,3) | Out-Null
    }
    run { Start-ScheduledTask -TaskName $name }
    disable { Disable-ScheduledTask -TaskName $name | Out-Null }
    remove { Unregister-ScheduledTask -TaskName $name -Confirm:$false; return }
}
Get-ScheduledTaskInfo -TaskName $name | Select-Object NextRunTime,LastRunTime,LastTaskResult
