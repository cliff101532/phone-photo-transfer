# Re-launch allow-lan.ps1 elevated with the same PowerShell host that runs this script
# (Windows PowerShell 5.1 from the shortcut, or pwsh if started manually).
$shell = (Get-Process -Id $PID).Path
$script = Join-Path $PSScriptRoot 'allow-lan.ps1'
Start-Process -FilePath $shell -Verb RunAs -WindowStyle Hidden -ArgumentList ('-NoProfile -ExecutionPolicy Bypass -File "' + $script + '"') -Wait
