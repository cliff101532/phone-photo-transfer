param([switch]$NoBrowser)
$ErrorActionPreference = 'Stop'
$projectRoot = $PSScriptRoot
$pythonExe = Join-Path $projectRoot '.venv\Scripts\python.exe'
$dataDir = Join-Path $projectRoot 'data'
$null = New-Item -ItemType Directory -Path $dataDir -Force
if (-not (Test-Path -LiteralPath $pythonExe)) { throw '找不到 Python 環境，請先雙擊「安裝.cmd」。' }
$port = 8765
$localUrl = "http://127.0.0.1:$port/"
$running = $false
try { $status = Invoke-RestMethod -Uri ($localUrl + 'api/health') -TimeoutSec 2; $running = $status.service -eq 'phone-photo-transfer' } catch {}
$addresses = @(Get-NetIPConfiguration | Where-Object { $_.IPv4DefaultGateway -and $_.IPv4Address } | Sort-Object @{Expression={if ($_.InterfaceAlias -match 'Wi-Fi|Wireless|無線') {0} else {1}}} | ForEach-Object { @{label=$_.InterfaceAlias;ip=$_.IPv4Address.IPAddress} })
@{port=$port;addresses=$addresses} | ConvertTo-Json -Depth 4 | Set-Content -LiteralPath (Join-Path $dataDir 'network.json') -Encoding utf8
$qrPublisher = Join-Path $projectRoot 'android\publish_update.py'
if (Test-Path -LiteralPath $qrPublisher) { & $pythonExe $qrPublisher }
if (-not $running) {
    $serverPath = Join-Path $projectRoot 'server.py'
    $serverProcess = Start-Process -FilePath $pythonExe -ArgumentList ('"' + $serverPath + '"') -WorkingDirectory $projectRoot -WindowStyle Hidden -RedirectStandardOutput (Join-Path $dataDir 'server.out.log') -RedirectStandardError (Join-Path $dataDir 'server.err.log') -PassThru
    $serverProcess.Id | Set-Content -LiteralPath (Join-Path $dataDir 'server.pid')
    for ($attempt = 0; $attempt -lt 30; $attempt++) {
        Start-Sleep -Milliseconds 500
        try { $status = Invoke-RestMethod -Uri ($localUrl + 'api/health') -TimeoutSec 1; if ($status.service -eq 'phone-photo-transfer') { $running = $true; break } } catch {}
        if ($serverProcess.HasExited) { break }
    }
    if (-not $running) { throw "接收器啟動失敗，請查看 $dataDir\server.err.log（連接埠 $port 可能已被占用）。" }
}
$organizer = Join-Path $projectRoot 'organize.py'
if (Test-Path -LiteralPath $organizer) { & $pythonExe $organizer }
if (-not $NoBrowser) { Start-Process $localUrl }
Write-Output "接收頁面：$localUrl"
Write-Output "照片資料夾：$projectRoot\收到的照片"
