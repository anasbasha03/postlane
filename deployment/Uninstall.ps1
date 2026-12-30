param([string]$DataDir=(Join-Path $env:LOCALAPPDATA 'Postlane'))
$ErrorActionPreference='Stop'
$root=Split-Path $PSScriptRoot -Parent
& (Join-Path $root '.venv\Scripts\python.exe') (Join-Path $root 'local_control.py') stop --data $DataDir
if ($LASTEXITCODE -ne 0) { throw 'Could not stop the application.' }
Unregister-ScheduledTask -TaskName ('Postlane-'+(Split-Path $DataDir -Leaf)) -Confirm:$false -ErrorAction SilentlyContinue
$desktop=[Environment]::GetFolderPath('Desktop')
foreach($name in @('Start Postlane','Stop Postlane','Restart Postlane','Open Postlane','Postlane Status','Backup Postlane')) {
    $path=Join-Path $desktop ($name+'.lnk')
    if(Test-Path -LiteralPath $path) { Remove-Item -LiteralPath $path }
}
Write-Host 'Startup and shortcuts removed. Customer databases, data, credentials, backups and application files were retained.'
