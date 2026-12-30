param(
    [string]$DataDir = (Join-Path $env:LOCALAPPDATA 'Postlane'),
    [int]$Port = 8010,
    [int]$N8nPort = 5678,
    [switch]$InstallPrerequisites
)
$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot -Parent
if ($Port -lt 1 -or $Port -gt 65535 -or $N8nPort -lt 1 -or $N8nPort -ge 65535 -or $Port -eq $N8nPort -or $Port -eq ($N8nPort+1)) { throw 'Choose distinct valid app, n8n and n8n worker ports.' }
Set-Location -LiteralPath $root
function Run-Checked([string]$Exe, [string[]]$Arguments) {
    & $Exe @Arguments
    if ($LASTEXITCODE -ne 0) { throw "Setup command failed: $Exe" }
}
if ($InstallPrerequisites) {
    # Official distribution packages; Windows retains its normal UAC prompts.
    Run-Checked 'winget.exe' @('install','--exact','--id','Python.Python.3.14','--source','winget')
    Run-Checked 'winget.exe' @('install','--exact','--id','OpenJS.NodeJS.LTS','--source','winget')
    Run-Checked 'winget.exe' @('install','--exact','--id','PostgreSQL.PostgreSQL.18','--source','winget','--interactive')
    Write-Host 'Finish the PostgreSQL installer and run Setup again in a new session so PATH is refreshed.'
    exit
}
if (-not (Get-Command python.exe -ErrorAction SilentlyContinue)) { throw 'Install Python 3.14, then rerun Setup (see CUSTOMER_INSTALLATION.md).' }
if (-not (Get-Command node.exe -ErrorAction SilentlyContinue)) { throw 'Install Node.js LTS, then rerun Setup.' }
if (Test-Path -LiteralPath (Join-Path $DataDir 'settings.dpapi')) { throw 'Existing installation detected. Use Upgrade.ps1 instead.' }
$pg = Get-Command pg_dump.exe -ErrorAction SilentlyContinue
$pgBin = if ($pg) { Split-Path $pg.Source } else { Read-Host 'Full PostgreSQL bin folder (for example C:\Program Files\PostgreSQL\18\bin)' }
if (-not (Test-Path -LiteralPath (Join-Path $pgBin 'pg_dump.exe'))) { throw 'PostgreSQL command-line tools are required.' }
foreach ($p in @($Port,$N8nPort,($N8nPort+1))) { if (Get-NetTCPConnection -LocalPort $p -State Listen -ErrorAction SilentlyContinue) { throw "Port $p is in use. Choose another setup port." } }
New-Item -ItemType Directory -Path $DataDir -Force | Out-Null
$DataDir = (Resolve-Path -LiteralPath $DataDir).Path
$identity = [System.Security.Principal.WindowsIdentity]::GetCurrent().Name
Run-Checked 'icacls.exe' @($DataDir,'/inheritance:r','/grant:r',"${identity}:(OI)(CI)F",'*S-1-5-18:(OI)(CI)F')
Run-Checked 'python.exe' @('-c','import sys; assert sys.version_info >= (3,14), "Python 3.14 required"')
Run-Checked 'python.exe' @('-m','venv',(Join-Path $root '.venv'))
$python = Join-Path $root '.venv\Scripts\python.exe'
Run-Checked $python @('-m','pip','install','--require-hashes','-r',(Join-Path $PSScriptRoot 'requirements.lock'))
Run-Checked 'npm.cmd' @('install','--prefix',(Join-Path $root 'runtime'),'--omit=dev','--no-audit','--no-fund')
if (-not (Test-Path -LiteralPath (Join-Path $root 'frontend\dist\index.html'))) {
    Push-Location (Join-Path $root 'frontend')
    try { Run-Checked 'npm.cmd' @('ci'); Run-Checked 'npm.cmd' @('run','build') } finally { Pop-Location }
}
Run-Checked $python @((Join-Path $PSScriptRoot 'bootstrap.py'),'--data',$DataDir,'--pg-bin',$pgBin,'--port',"$Port",'--n8n-port',"$N8nPort")
Run-Checked $python @((Join-Path $PSScriptRoot 'configure_n8n.py'),'--data',$DataDir)
& (Join-Path $PSScriptRoot 'Register-Startup.ps1') -DataDir $DataDir
Run-Checked $python @((Join-Path $root 'local_control.py'),'start','--data',$DataDir)
$ready = $false
for ($i=0; $i -lt 60; $i++) {
    try { $null=Invoke-WebRequest -UseBasicParsing "http://127.0.0.1:$Port/health/ready" -TimeoutSec 2; $ready=$true; break } catch { Start-Sleep -Seconds 2 }
}
if (-not $ready) { throw 'Backend is not ready. Open Status and inspect the private data logs folder.' }
Write-Host 'Installation ready. Use the Postlane desktop icon, configure n8n credentials, then verify Gmail under Mailbox settings.'
Start-Process "http://127.0.0.1:$Port/app"
