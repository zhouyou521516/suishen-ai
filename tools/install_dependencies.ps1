$ErrorActionPreference = "Stop"
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)

$root = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$requirements = Join-Path $root "requirements.txt"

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

$python = Find-Python
if (-not $python) {
    throw "没有找到 Python 3.11+。请先安装 Python，并勾选 Add Python to PATH。"
}

Write-Host "使用 Python：$python"
Write-Host "正在安装高精度常驻语音识别依赖，首次安装可能需要几分钟..."
& $python -m pip install --disable-pip-version-check `
    --index-url https://mirrors.aliyun.com/pypi/simple/ `
    --trusted-host mirrors.aliyun.com `
    -r $requirements
if ($LASTEXITCODE -ne 0) {
    Write-Host "国内镜像不可用，改用 PyPI 官方源重试..." -ForegroundColor Yellow
    & $python -m pip install --disable-pip-version-check -r $requirements
}
if ($LASTEXITCODE -ne 0) {
    throw "依赖安装失败。请检查网络或代理设置。"
}

& $python -c "from faster_whisper import WhisperModel; print('faster-whisper 已就绪')"
if ($LASTEXITCODE -ne 0) {
    throw "faster-whisper 验证失败。"
}

$localAdb = Join-Path $root "platform-tools\adb.exe"
$systemAdb = Get-Command adb.exe -ErrorAction SilentlyContinue
if (-not (Test-Path -LiteralPath $localAdb) -and -not $systemAdb) {
    Write-Host "正在下载 Android Platform-Tools（用于连接手机）..."
    $tmpRoot = Join-Path $root "data\tmp"
    New-Item -ItemType Directory -Force -Path $tmpRoot | Out-Null
    $stamp = [Guid]::NewGuid().ToString("N")
    $zipPath = Join-Path $tmpRoot "platform-tools-$stamp.zip"
    $extractPath = Join-Path $tmpRoot "platform-tools-$stamp"
    try {
        $previousProgress = $ProgressPreference
        $ProgressPreference = "SilentlyContinue"
        Invoke-WebRequest -UseBasicParsing `
            -Uri "https://dl.google.com/android/repository/platform-tools-latest-windows.zip" `
            -OutFile $zipPath
        $ProgressPreference = $previousProgress
        Expand-Archive -LiteralPath $zipPath -DestinationPath $extractPath -Force
        Copy-Item -LiteralPath (Join-Path $extractPath "platform-tools") -Destination $root -Recurse -Force
        Write-Host "Android Platform-Tools 已就绪。" -ForegroundColor Green
    }
    catch {
        Write-Host "Platform-Tools 下载失败。USB/Wi-Fi 手机连接需要 adb，可稍后重新双击本脚本。" -ForegroundColor Yellow
        Write-Host $_.Exception.Message -ForegroundColor Yellow
    }
    finally {
        Remove-Item -LiteralPath $zipPath -Force -ErrorAction SilentlyContinue
        Remove-Item -LiteralPath $extractPath -Recurse -Force -ErrorAction SilentlyContinue
    }
}
else {
    Write-Host "adb 已就绪。" -ForegroundColor Green
}

Write-Host ""
Write-Host "安装完成。现在可以双击 启动.bat。" -ForegroundColor Green
