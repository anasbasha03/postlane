param([string]$DataDir=(Join-Path $env:LOCALAPPDATA 'Postlane'))
$ErrorActionPreference='Stop'
$root=Split-Path $PSScriptRoot -Parent
$python=Join-Path $root '.venv\Scripts\python.exe'
function Checked([string[]]$Arguments) { & $python @Arguments; if($LASTEXITCODE -ne 0){throw 'Upgrade step failed. Application left stopped for inspection.'} }
Checked @((Join-Path $root 'local_control.py'),'stop','--data',$DataDir)
Checked @((Join-Path $PSScriptRoot 'backup.py'),'--data',$DataDir)
Checked @('-m','pip','install','--require-hashes','-r',(Join-Path $PSScriptRoot 'requirements.lock'))
Checked @((Join-Path $root 'local_control.py'),'migrate','--data',$DataDir)
Checked @((Join-Path $root 'local_control.py'),'start','--data',$DataDir)
Write-Host 'Upgrade complete. Existing provider credentials retained. Follow release notes for any workflow-only updates.'
