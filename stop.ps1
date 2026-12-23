$ErrorActionPreference = 'Stop'
$pidFile = Join-Path $PSScriptRoot 'data\server.pid'
if (Test-Path -LiteralPath $pidFile) {
    $serverPid = [int](Get-Content -LiteralPath $pidFile -Raw).Trim()
    $server = Get-CimInstance Win32_Process -Filter "ProcessId=$serverPid"
    $expectedExe = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
    $expectedScript = Join-Path $PSScriptRoot 'server.py'
    if ($server -and $server.ExecutablePath -eq $expectedExe -and $server.CommandLine.Contains($expectedScript)) {
        # The Windows venv launcher may spawn the actual interpreter as a child.
        $children = Get-CimInstance Win32_Process -Filter "ParentProcessId=$serverPid"
        foreach ($child in $children) {
            if ($child.Name -eq 'python.exe' -and $child.CommandLine.Contains($expectedScript)) { Stop-Process -Id $child.ProcessId }
        }
        Stop-Process -Id $serverPid -ErrorAction SilentlyContinue
        Write-Output '接收器已停止。'
    } else { Write-Output '接收器已停止，或 PID 已不屬於本程式。' }
}
