param(
    [ValidateSet("auto", "usb", "wifi")]
    [string]$Mode = "auto",
    [switch]$NoBrowser
)

$ErrorActionPreference = "Stop"
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)

$root = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$dataDir = Join-Path $root "data"
New-Item -ItemType Directory -Force -Path $dataDir | Out-Null
$url = "http://127.0.0.1:8766/"

function Open-HostPage {
    if (-not $NoBrowser) {
        Start-Process $url
    }
    Write-Host "电脑端页面：$url"
}

function Test-Server {
    try {
        $response = Invoke-WebRequest -UseBasicParsing -Uri "${url}api/health" -TimeoutSec 2
        return $response.StatusCode -eq 200
    }
    catch {
        return $false
    }
}

function Test-ServerPort {
    $client = [System.Net.Sockets.TcpClient]::new()
    try {
        $pending = $client.BeginConnect("127.0.0.1", 8766, $null, $null)
        if (-not $pending.AsyncWaitHandle.WaitOne(300)) {
            return $false
        }
        $client.EndConnect($pending)
        return $true
    }
    catch {
        return $false
    }
    finally {
        $client.Close()
    }
}

function Wait-Server([int]$timeoutSeconds = 150) {
    for ($i = 0; $i -lt ($timeoutSeconds * 2); $i++) {
        if (Test-Server) {
            return $true
        }
        Start-Sleep -Milliseconds 500
    }
    return $false
}

function Find-Python {
    $candidates = @()
    $py = Get-Command py.exe -ErrorAction SilentlyContinue
    if ($py) {
        try {
            $resolved = & $py.Source -3.11 -c "import sys; print(sys.executable)" 2>$null
            if ($LASTEXITCODE -eq 0 -and $resolved) {
                $candidates += $resolved.Trim()
            }
        }
        catch {
        }
    }
    $python = Get-Command python.exe -ErrorAction SilentlyContinue
    if ($python) {
        $candidates += $python.Source
    }
    $candidates += (Join-Path $root "python\python.exe")

    foreach ($candidate in ($candidates | Select-Object -Unique)) {
        if (-not $candidate -or $candidate -match '\\WindowsApps\\' -or -not (Test-Path -LiteralPath $candidate)) {
            continue
        }
        & $candidate -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 11) else 1)" 2>$null
        if ($LASTEXITCODE -eq 0) {
            return $candidate
        }
    }
    return $null
}

function Start-ServerIfNeeded {
    if (Test-Server) {
        Write-Host "服务器已在运行"
        return
    }
    if (Test-ServerPort) {
        Write-Host "端口 8766 已打开，正在等待服务完成启动..."
        if (Wait-Server) {
            Write-Host "服务器已就绪"
            return
        }
        throw "8766 端口被占用，但服务没有响应。请关闭占用该端口的程序后重试。"
    }

    $python = Find-Python
    if (-not $python) {
        throw "没有找到可用的 Python 3.11+。请安装 Python 3.11 或更高版本，安装时勾选 Add Python to PATH。"
    }
    & $python -c "import faster_whisper" 2>$null
    if ($LASTEXITCODE -ne 0) {
        Write-Host "提示：faster-whisper 尚未安装，将先回退到系统识别。建议双击“安装依赖.bat”。" -ForegroundColor Yellow
    }

    $stdout = Join-Path $dataDir "server.log"
    $stderr = Join-Path $dataDir "server.err.log"
    $process = Start-Process -FilePath $python `
        -ArgumentList "app.py" `
        -WorkingDirectory $root `
        -WindowStyle Hidden `
        -RedirectStandardOutput $stdout `
        -RedirectStandardError $stderr `
        -PassThru
    Write-Host "正在启动服务（首次下载语音模型可能需要几分钟）..."
    if (-not (Wait-Server)) {
        if ($process.HasExited) {
            Write-Host "服务器进程已退出。" -ForegroundColor Red
        }
        if (Test-Path -LiteralPath $stderr) {
            $tail = Get-Content -LiteralPath $stderr -Encoding UTF8 -Tail 30 -ErrorAction SilentlyContinue
            if ($tail) {
                Write-Host "错误日志：$stderr"
                $tail | ForEach-Object { Write-Host $_ }
            }
        }
        throw "服务器启动失败，请查看 $stderr"
    }
    Write-Host "服务器已启动，PID=$($process.Id)"
}

function Find-Adb {
    $candidates = @(
        (Join-Path $root "platform-tools\adb.exe"),
        (Join-Path $env:LOCALAPPDATA "Android\Sdk\platform-tools\adb.exe")
    )
    foreach ($candidate in $candidates) {
        if (Test-Path -LiteralPath $candidate) {
            return $candidate
        }
    }
    $command = Get-Command adb.exe -ErrorAction SilentlyContinue
    if ($command) {
        return $command.Source
    }
    return $null
}

function Get-OnlineDevice([string]$adb) {
    $devices = & $adb devices 2>$null
    if ($LASTEXITCODE -ne 0) {
        return $null
    }
    $line = @($devices | Where-Object { $_ -match "\sdevice(\s|$)" } | Select-Object -First 1)
    if (-not $line) {
        return $null
    }
    return (($line[0] -split "\s+")[0])
}

function Show-AdbStatus([string]$adb) {
    $devices = & $adb devices 2>$null
    Write-Host ($devices -join "`n")
}

function Open-OnPhone([string]$adb, [string]$serial) {
    & $adb -s $serial reverse tcp:8766 tcp:8766 | Out-Null
    if ($LASTEXITCODE -ne 0) {
        throw "adb reverse 失败。请确认手机仍处于调试授权状态。"
    }
    & $adb -s $serial shell am start -a android.intent.action.VIEW -d $url | Out-Null
    Write-Host "手机已打开：$url"
    Write-Host "电脑浏览器打开的是电脑摄像头；手机页面才会调用手机摄像头。"
}

function Get-MdnsServices([string]$adb) {
    try {
        return @(& $adb mdns services 2>$null)
    }
    catch {
        return @()
    }
}

function Connect-MdnsDevice([string]$adb, [string]$serviceType) {
    $services = Get-MdnsServices $adb
    $pattern = [regex]::Escape($serviceType) + "\s+(\S+)"
    foreach ($line in $services) {
        $match = [regex]::Match($line, $pattern)
        if (-not $match.Success) {
            continue
        }
        $address = $match.Groups[1].Value
        Write-Host "尝试无线连接：$address"
        & $adb connect $address | Out-Null
        Start-Sleep -Milliseconds 900
        $serial = Get-OnlineDevice $adb
        if ($serial) {
            return $serial
        }
    }
    return $null
}

function Connect-PhoneWifi([string]$adb) {
    Write-Host ""
    Write-Host "同一 Wi-Fi 连接（Android 11 及以上）" -ForegroundColor Cyan
    Write-Host "1. 手机和电脑连同一个 Wi-Fi。"
    Write-Host "2. 打开 设置 > 开发者选项 > 无线调试。"
    Write-Host "3. 点“使用配对码配对设备”，保持弹窗不要关闭。"
    Write-Host "4. 弹窗里有“IP 地址和端口”和六位配对码。"
    Write-Host ""

    $pairAddress = (Read-Host "输入配对弹窗里的 IP:端口").Trim()
    if (-not $pairAddress) {
        throw "没有输入配对地址。"
    }
    $pairCode = (Read-Host "输入六位配对码").Trim()
    if (-not $pairCode) {
        throw "没有输入配对码。"
    }

    & $adb pair $pairAddress $pairCode
    if ($LASTEXITCODE -ne 0) {
        throw "无线配对失败。请确认手机弹出的配对地址和配对码仍然有效。"
    }
    Write-Host "配对成功，正在查找无线调试连接端口..."

    $serial = $null
    for ($i = 0; $i -lt 12 -and -not $serial; $i++) {
        $serial = Connect-MdnsDevice $adb "_adb-tls-connect._tcp."
        if (-not $serial) {
            Start-Sleep -Seconds 1
        }
    }

    if (-not $serial) {
        Write-Host "没有自动发现连接端口，请查看无线调试主页显示的“IP 地址和端口”。" -ForegroundColor Yellow
        $connectAddress = (Read-Host "输入无线调试主页的 IP:端口").Trim()
        if ($connectAddress) {
            & $adb connect $connectAddress | Out-Null
            Start-Sleep -Seconds 1
            $serial = Get-OnlineDevice $adb
        }
    }
    if (-not $serial) {
        throw "无线调试连接失败。请确认手机和电脑在同一 Wi-Fi，且路由器未开启设备隔离（AP Isolation）。"
    }
    return $serial
}

function Show-UsbHelp {
    Write-Host "没有检测到已授权的 USB 手机。" -ForegroundColor Yellow
    Write-Host "USB 方式请按顺序检查："
    Write-Host "1. 换一根能传数据的 USB 线，直插机箱后置 USB 口。"
    Write-Host "2. 手机开发者选项里打开 USB 调试。"
    Write-Host "3. 通知栏 USB 用途选“传输文件”。"
    Write-Host "4. 手机上弹出“允许 USB 调试”时点允许。"
    Write-Host "5. 再双击 连接手机.bat。"
}

Start-ServerIfNeeded

$adb = Find-Adb
if (-not $adb) {
    Write-Host "没有找到 adb.exe。可把 Android platform-tools 解压到 $root\platform-tools，或安装 Android SDK。" -ForegroundColor Yellow
    Open-HostPage
    exit 0
}

$serial = Get-OnlineDevice $adb
if ($serial -and $Mode -ne "wifi") {
    Open-OnPhone $adb $serial
    exit 0
}

if ($Mode -in @("auto", "wifi")) {
    $serial = Connect-MdnsDevice $adb "_adb-tls-connect._tcp."
    if ($serial) {
        Write-Host "已通过同一 Wi-Fi 连接手机。"
        Open-OnPhone $adb $serial
        exit 0
    }
}

if ($Mode -eq "wifi") {
    $serial = Connect-PhoneWifi $adb
    if ($serial) {
        Open-OnPhone $adb $serial
        exit 0
    }
}

Show-AdbStatus $adb
if ($Mode -eq "usb") {
    Show-UsbHelp
}
else {
    Write-Host "手机尚未连接。" -ForegroundColor Yellow
    Write-Host "USB：双击 连接手机.bat。"
    Write-Host "同一 Wi-Fi：双击 连接手机-WiFi.bat（需要 Android 无线调试，无需数据线）。"
}
Open-HostPage
