param([Parameter(Mandatory=$true)][string]$DataDir)
$ErrorActionPreference='Stop'
$root=Split-Path $PSScriptRoot -Parent
$python=Join-Path $root '.venv\Scripts\pythonw.exe'
$control=Join-Path $root 'local_control.py'
$identity=[System.Security.Principal.WindowsIdentity]::GetCurrent().Name
$taskName='Postlane-' + (Split-Path $DataDir -Leaf)
$arguments='"' + $control + '" supervise --data "' + $DataDir + '"'
$action=New-ScheduledTaskAction -Execute $python -Argument $arguments -WorkingDirectory $root
$trigger=New-ScheduledTaskTrigger -AtLogOn -User $identity
$settings=New-ScheduledTaskSettingsSet -StartWhenAvailable -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1) -ExecutionTimeLimit ([TimeSpan]::Zero) -MultipleInstances IgnoreNew -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
$principal=New-ScheduledTaskPrincipal -UserId $identity -LogonType Interactive -RunLevel Limited
Register-ScheduledTask -TaskName $taskName -Action $action -Trigger $trigger -Settings $settings -Principal $principal -Force | Out-Null
$shell=New-Object -ComObject WScript.Shell
$desktop=[Environment]::GetFolderPath('Desktop')
foreach($item in @(@('Start Postlane','start'),@('Stop Postlane','stop'),@('Restart Postlane','restart'),@('Open Postlane','open'))) {
    $shortcut=$shell.CreateShortcut((Join-Path $desktop ($item[0]+'.lnk')))
    $shortcut.TargetPath=$python
    $shortcut.Arguments='"'+$control+'" '+$item[1]+' --data "'+$DataDir+'"'
    $shortcut.WorkingDirectory=$root
    $shortcut.Save()
}
$status=$shell.CreateShortcut((Join-Path $desktop 'Postlane Status.lnk'))
$status.TargetPath='powershell.exe'
$status.Arguments='-NoProfile -NoExit -Command "& '''+(Join-Path $root '.venv\Scripts\python.exe')+''' '''+$control+''' status --data '''+$DataDir+'''"'
$status.Save()
$backup=$shell.CreateShortcut((Join-Path $desktop 'Backup Postlane.lnk'))
$backup.TargetPath='powershell.exe'
$backup.Arguments='-NoProfile -NoExit -Command "& '''+(Join-Path $root '.venv\Scripts\python.exe')+''' '''+(Join-Path $PSScriptRoot 'backup.py')+''' --data '''+$DataDir+'''"'
$backup.WorkingDirectory=$root
$backup.Save()
Write-Host 'Startup registered for this Windows user at sign-in. Desktop controls created.'
& (Join-Path $PSScriptRoot 'Create-Shortcut.ps1') -DataDir $DataDir
