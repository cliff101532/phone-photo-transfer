# 隨拍傳一鍵安裝：建立 Python 環境、安裝套件、建立捷徑。可以重複執行。
# 由「安裝.cmd」呼叫。-Unattended：不詢問，略過 Python 自動安裝、桌面捷徑、防火牆與啟動。
param([switch]$Unattended)
$ErrorActionPreference = 'Stop'
$root = $PSScriptRoot

function Ask([string]$question) {
    if ($Unattended) { return $false }
    $answer = Read-Host "$question (Y/n)"
    return [string]::IsNullOrWhiteSpace($answer) -or $answer -match '^[Yy]'
}

function Find-Python {
    # Pinned wheels in requirements.txt target CPython 3.13.
    $probe = 'import sys; print(sys.version_info[:2] == (3, 13), sys.executable)'
    $candidates = @()
    if (Get-Command py -ErrorAction SilentlyContinue) { $candidates += , @('py', '-3.13') }
    if (Get-Command python -ErrorAction SilentlyContinue) { $candidates += , @('python') }
    $default = Join-Path $env:LOCALAPPDATA 'Programs\Python\Python313\python.exe'
    if (Test-Path -LiteralPath $default) { $candidates += , @($default) }
    foreach ($candidate in $candidates) {
        try {
            $exe = $candidate[0]
            $extra = @($candidate | Select-Object -Skip 1)
            $output = & $exe @extra -c $probe 2>$null
            if ($LASTEXITCODE -eq 0 -and "$output" -match '^True (.+)$') { return $Matches[1].Trim() }
        } catch {}
    }
    return $null
}

Write-Host '== 隨拍傳 安裝程式 ==' -ForegroundColor Cyan
Write-Host "安裝位置：$root"

# Files extracted from a downloaded zip carry "Mark of the Web"; clear it for our own scripts only.
Get-ChildItem -LiteralPath $root -Recurse -File -Include *.ps1, *.py, *.cmd -ErrorAction SilentlyContinue |
    Where-Object { $_.FullName -notmatch '\\\.venv\\' } | Unblock-File -ErrorAction SilentlyContinue

# 1. Python 3.13
$python = Find-Python
if (-not $python) {
    Write-Host '找不到 Python 3.13。' -ForegroundColor Yellow
    if ((Get-Command winget -ErrorAction SilentlyContinue) -and (Ask '要用 winget 安裝 Python 3.13（只裝給目前使用者）嗎？')) {
        winget install --id Python.Python.3.13 --exact --scope user
        $env:Path = [Environment]::GetEnvironmentVariable('Path', 'User') + ';' + [Environment]::GetEnvironmentVariable('Path', 'Machine')
        $python = Find-Python
    }
    if (-not $python) {
        throw '請先安裝 Python 3.13（https://www.python.org/downloads/ ，安裝時勾選 Add python.exe to PATH），再重新執行「安裝.cmd」。'
    }
}
Write-Host "使用 Python：$python"

# 2. 虛擬環境與套件
$venv = Join-Path $root '.venv'
$venvPython = Join-Path $venv 'Scripts\python.exe'
if (Test-Path -LiteralPath $venvPython) {
    # A .venv copied from another computer points at a Python that does not exist here.
    $healthy = & $venvPython -c 'import sys; print(sys.version_info[:2] == (3, 13))' 2>$null
    if ("$healthy" -ne 'True') {
        Write-Host '現有 .venv 無法使用，重新建立…'
        Remove-Item -LiteralPath $venv -Recurse -Force
    }
}
if (-not (Test-Path -LiteralPath $venvPython)) {
    Write-Host '建立 Python 虛擬環境…'
    & $python -m venv $venv
    if ($LASTEXITCODE -ne 0) { throw '建立 .venv 失敗。' }
}
Write-Host '安裝套件（約 150 MB，需要網路，第一次約 1～3 分鐘）…'
& $venvPython -m pip install --disable-pip-version-check --quiet -r (Join-Path $root 'requirements.txt')
if ($LASTEXITCODE -ne 0) { throw '套件安裝失敗，請確認網路後重新執行「安裝.cmd」。' }

# 3. 捷徑（路徑依目前資料夾產生，搬移資料夾後重新執行本程式即可）
$shell = New-Object -ComObject WScript.Shell
$powershell = Join-Path $env:SystemRoot 'System32\WindowsPowerShell\v1.0\powershell.exe'
function New-Shortcut([string]$path, [string]$target, [string]$arguments, [int]$style) {
    $link = $shell.CreateShortcut($path)
    $link.TargetPath = $target
    $link.Arguments = $arguments
    $link.WorkingDirectory = $root
    $link.WindowStyle = $style
    $link.Save()
}
function Script-Arguments([string]$script) { '-NoProfile -ExecutionPolicy Bypass -File "' + (Join-Path $root $script) + '"' }

$inbox = Join-Path $root '收到的照片'
$entry = Join-Path $root '使用入口'
$null = New-Item -ItemType Directory -Force -Path $inbox, $entry
New-Shortcut (Join-Path $root '啟動照片接收器.lnk') $powershell (Script-Arguments 'start.ps1') 7
New-Shortcut (Join-Path $root '停止照片接收器.lnk') $powershell (Script-Arguments 'stop.ps1') 7
New-Shortcut (Join-Path $root '允許手機連線.lnk') $powershell (Script-Arguments 'elevate-firewall.ps1') 7
New-Shortcut (Join-Path $entry '01_開啟收到的照片.lnk') $inbox '' 1
Write-Host '已建立捷徑：啟動照片接收器、停止照片接收器、允許手機連線。'

if (Ask '要在桌面也放一個「啟動照片接收器」捷徑嗎？') {
    New-Shortcut (Join-Path ([Environment]::GetFolderPath('Desktop')) '啟動照片接收器.lnk') $powershell (Script-Arguments 'start.ps1') 7
}

# 4. 防火牆（需要系統管理員核准）
if (Ask '要允許同一個 Wi-Fi 的手機連到這台電腦嗎？（會跳出系統管理員確認）') {
    try { & (Join-Path $root 'elevate-firewall.ps1') }
    catch { Write-Host '防火牆設定未完成；之後可以雙擊「允許手機連線」再試一次。' -ForegroundColor Yellow }
}

Write-Host ''
Write-Host '安裝完成。' -ForegroundColor Green
Write-Host '之後每次使用：雙擊「啟動照片接收器」，手機掃 QR Code。'
if (Ask '現在就啟動照片接收器嗎？') { & (Join-Path $root 'start.ps1') }
