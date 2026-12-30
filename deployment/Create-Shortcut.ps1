param([Parameter(Mandatory=$true)][string]$DataDir)
$ErrorActionPreference='Stop'
$root=Split-Path $PSScriptRoot -Parent
$python=Join-Path $root '.venv\Scripts\pythonw.exe'
$control=Join-Path $root 'local_control.py'
$DataDir=(Resolve-Path -LiteralPath $DataDir).Path
if (-not (Test-Path -LiteralPath $python) -or -not (Test-Path -LiteralPath $control)) { throw 'Postlane runtime was not found.' }
$desktop=[Environment]::GetFolderPath('Desktop')
$shell=New-Object -ComObject WScript.Shell
$shortcutPath=Join-Path $desktop 'Postlane.lnk'
$shortcut=$shell.CreateShortcut($shortcutPath)
if ((Test-Path -LiteralPath $shortcutPath) -and ($shortcut.TargetPath -ne $python -or $shortcut.Arguments -notlike ('*'+$control+'*'))) {
    throw 'An unrelated Postlane shortcut already exists. It was not changed.'
}
$iconPath=Join-Path $DataDir 'postlane.ico'
if (-not (Test-Path -LiteralPath $iconPath)) {
    # Draw the existing green envelope mark locally; no image downloads needed.
    Add-Type -AssemblyName System.Drawing
    if (-not ('Postlane.NativeIcon' -as [type])) {
        Add-Type -Namespace Postlane -Name NativeIcon -MemberDefinition '[System.Runtime.InteropServices.DllImport("user32.dll")] public static extern bool DestroyIcon(System.IntPtr handle);'
    }
    $bitmap=New-Object System.Drawing.Bitmap(128,128)
    $graphics=[System.Drawing.Graphics]::FromImage($bitmap)
    $brush=New-Object System.Drawing.SolidBrush([System.Drawing.ColorTranslator]::FromHtml('#2d705b'))
    $pen=New-Object System.Drawing.Pen([System.Drawing.Color]::White,6)
    $handle=[IntPtr]::Zero
    try {
        $graphics.SmoothingMode=[System.Drawing.Drawing2D.SmoothingMode]::AntiAlias
        $graphics.FillRectangle($brush,4,4,120,120)
        $graphics.DrawRectangle($pen,25,38,78,53)
        $graphics.DrawLine($pen,25,39,64,67)
        $graphics.DrawLine($pen,64,67,103,39)
        $handle=$bitmap.GetHicon()
        $icon=[System.Drawing.Icon]::FromHandle($handle)
        $stream=[System.IO.File]::Open($iconPath,[System.IO.FileMode]::CreateNew)
        try { $icon.Save($stream) } finally { $stream.Dispose();$icon.Dispose() }
    } finally {
        if ($handle -ne [IntPtr]::Zero) { $null=[Postlane.NativeIcon]::DestroyIcon($handle) }
        $pen.Dispose();$brush.Dispose();$graphics.Dispose();$bitmap.Dispose()
    }
}
$shortcut.TargetPath=$python
$shortcut.Arguments='"'+$control+'" open --data "'+$DataDir+'"'
$shortcut.WorkingDirectory=$root
$shortcut.IconLocation=$iconPath+',0'
$shortcut.Description='Start Postlane and open your personal inbox.'
$shortcut.WindowStyle=7
$shortcut.Save()
$setupScript=Join-Path $PSScriptRoot 'setup_login.py'
$setupPath=Join-Path $desktop 'Postlane Login Setup.lnk'
$setup=$shell.CreateShortcut($setupPath)
if ((Test-Path -LiteralPath $setupPath) -and ($setup.TargetPath -ne $python -or $setup.Arguments -notlike ('*'+$setupScript+'*'))) {
    throw 'An unrelated login setup shortcut already exists. It was not changed.'
}
$setup.TargetPath=$python
$setup.Arguments='"'+$setupScript+'" --data "'+$DataDir+'"'
$setup.WorkingDirectory=$root
$setup.IconLocation=$iconPath+',0'
$setup.Description='Choose or reset your local Postlane owner login privately.'
$setup.WindowStyle=1
$setup.Save()
Write-Host 'Postlane desktop shortcut created. Double-click Postlane to start and open your inbox.'
