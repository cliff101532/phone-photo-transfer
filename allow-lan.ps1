# Run by the supplied shortcut with Windows UAC approval when needed.
$ErrorActionPreference = 'Stop'
$ruleName = 'PhonePhotoTransfer-8765-LAN'
$interpreter = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
$baseInterpreter = (& $interpreter -c 'import sys; print(sys._base_executable)').Trim()
$rule = Get-NetFirewallRule -Name $ruleName -ErrorAction SilentlyContinue
if (-not $rule) {
    New-NetFirewallRule -Name $ruleName -DisplayName '手機照片接收器（僅本機子網路 TCP 8765）' -Direction Inbound -Action Allow -Protocol TCP -LocalPort 8765 -RemoteAddress LocalSubnet -Profile Any -Program $baseInterpreter -EdgeTraversalPolicy Block | Out-Null
} else {
    Enable-NetFirewallRule -Name $ruleName
}
Write-Output '已允許同一子網路的手機連線。請重新掃描 QR Code。'
