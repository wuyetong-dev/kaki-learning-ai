# 生产启动：前端构建产物由后端直接托管，单端口对外，不再依赖 Vite dev server。
#
# 与 start.ps1 的区别：
#   start.ps1      开发/演示：Vite dev server（5174）+ 后端（8001），带 HMR 与 /api 代理
#   start-prod.ps1 部署：只跑 uvicorn，前端与 API 同源同端口，SPA 路由由后端兜底
#
# 用法：
#   .\start-prod.ps1                      # 构建（有变化时）并启动
#   .\start-prod.ps1 -SkipBuild           # 直接用现有 dist 启动
#   .\start-prod.ps1 -Port 8080           # 换端口

param(
    [int]$Port = 8001,
    [string]$BindHost = "0.0.0.0",
    [switch]$SkipBuild,
    [switch]$NoBrowser
)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
$Runtime = Join-Path $Root ".runtime"
$Backend = Join-Path $Root "backend"
$Frontend = Join-Path $Root "frontend"
$Python = Join-Path $Root ".venv311\Scripts\python.exe"
$Dist = Join-Path $Frontend "dist"

New-Item -ItemType Directory -Path $Runtime -Force | Out-Null

if (-not (Test-Path -LiteralPath (Join-Path $Root ".env"))) {
    throw "缺少 .env。请复制 .env.example 为 .env，并填写：MODE=production、强随机 SECRET_KEY、LLM_PROVIDER=deepseek 与 DEEPSEEK_API_KEY。"
}

# Python 环境：缺失时自动创建。带构建产物的部署包无需 Node，只要 Python 3.11。
if (-not (Test-Path -LiteralPath $Python)) {
    Write-Host "首次运行：正在创建 Python 3.11 虚拟环境..." -ForegroundColor Cyan
    & py -3.11 -m venv (Join-Path $Root ".venv311")
    if ($LASTEXITCODE -ne 0) { throw "未找到 Python 3.11。请安装后重试。" }
}
$requirementsStamp = Join-Path $Runtime "python-dependencies.ready"
if (-not (Test-Path -LiteralPath $requirementsStamp)) {
    Write-Host "首次运行：正在安装后端依赖（体积较大，请保持网络连接）..." -ForegroundColor Cyan
    & $Python -m pip install --upgrade pip
    & $Python -m pip install -r (Join-Path $Backend "requirements.txt")
    if ($LASTEXITCODE -ne 0) { throw "后端依赖安装失败，请检查网络后重试。" }
    Set-Content -LiteralPath $requirementsStamp -Value "ready" -Encoding utf8
}

# 前端产物：构建目录会被清空，避免 dist 无限累积历史 chunk。
# 只有在真的需要构建时才要求 node_modules —— 部署包自带 dist，不需要 Node。
if (-not $SkipBuild) {
    if (-not (Test-Path -LiteralPath (Join-Path $Frontend "node_modules"))) {
        throw "需要重新构建前端但缺少 node_modules。先运行一次 .\start.ps1 完成 npm 安装，或改用 -SkipBuild 直接使用包内已构建好的 frontend\dist。"
    }
    Write-Host "正在构建前端..." -ForegroundColor Cyan
    Push-Location $Frontend
    try {
        if (Test-Path -LiteralPath $Dist) { Remove-Item -LiteralPath $Dist -Recurse -Force }
        & npm.cmd run build
        if ($LASTEXITCODE -ne 0) { throw "前端构建失败。" }
    }
    finally { Pop-Location }
}
if (-not (Test-Path -LiteralPath (Join-Path $Dist "index.html"))) {
    throw "未找到 frontend\dist\index.html。去掉 -SkipBuild 重新运行。"
}

& (Join-Path $Root "stop.ps1") -Quiet

$backendOut = Join-Path $Runtime "prod-backend.out.log"
$backendErr = Join-Path $Runtime "prod-backend.err.log"

# 生产模式由后端托管前端
$env:SERVE_FRONTEND = "true"
$env:MODE = "production"

Write-Host "正在启动生产服务（前端 + API 同源）..." -ForegroundColor Cyan
$process = Start-Process -FilePath $Python `
    -ArgumentList @("-m", "uvicorn", "app:app", "--host", $BindHost, "--port", "$Port", "--workers", "1") `
    -WorkingDirectory $Backend -WindowStyle Hidden `
    -RedirectStandardOutput $backendOut -RedirectStandardError $backendErr -PassThru

@{ backend = $process.Id; frontend = $null; mode = "production" } |
    ConvertTo-Json | Set-Content -LiteralPath (Join-Path $Runtime "processes.json") -Encoding utf8

function Wait-Endpoint([string]$Url, [int]$Seconds) {
    $deadline = (Get-Date).AddSeconds($Seconds)
    while ((Get-Date) -lt $deadline) {
        try {
            $response = Invoke-WebRequest -UseBasicParsing -Uri $Url -TimeoutSec 3
            if ($response.StatusCode -ge 200 -and $response.StatusCode -lt 500) { return $true }
        }
        catch { Start-Sleep -Milliseconds 700 }
    }
    return $false
}

if (-not (Wait-Endpoint "http://127.0.0.1:$Port/api/health" 120)) {
    throw "后端启动超时。请查看 $backendErr"
}

Write-Host "正在校验部署自检项..." -ForegroundColor Cyan
$checks = @(
    @{ Url = "http://127.0.0.1:$Port/api/health"; Desc = "API 健康检查"; Expect = 200 },
    @{ Url = "http://127.0.0.1:$Port/";           Desc = "前端首页";     Expect = 200 },
    @{ Url = "http://127.0.0.1:$Port/darya";      Desc = "SPA 深链接 /darya"; Expect = 200 },
    @{ Url = "http://127.0.0.1:$Port/darya/login"; Desc = "SPA 深链接 /darya/login"; Expect = 200 }
)
$failures = 0
foreach ($check in $checks) {
    try {
        $resp = Invoke-WebRequest -UseBasicParsing -Uri $check.Url -TimeoutSec 15
        $ok = $resp.StatusCode -eq $check.Expect
    }
    catch {
        $ok = $false
        $resp = $null
    }
    if ($ok) {
        Write-Host "  PASS: $($check.Desc) -> $($check.Expect)" -ForegroundColor Green
    }
    else {
        $code = if ($resp) { $resp.StatusCode } else { "N/A" }
        Write-Host "  FAIL: $($check.Desc) -> $code" -ForegroundColor Red
        $failures++
    }
}

# 关键：确认前端不是靠 Vite 代理在调后端
$health = Invoke-RestMethod -Uri "http://127.0.0.1:$Port/api/health" -TimeoutSec 15
Write-Host ""
Write-Host "  数据库引擎: $($health.services.database)" -ForegroundColor Gray
Write-Host "  Provider:   $($health.provider)  mock=$($health.mock)" -ForegroundColor Gray
Write-Host "  对话链路:   $($health.llm.conversation.provider) / $($health.llm.conversation.mode)" -ForegroundColor Gray

if ($failures -gt 0) {
    throw "部署自检未通过（$failures 项失败）。"
}

Write-Host ""
Write-Host "生产服务已就绪： http://$BindHost`:$Port/" -ForegroundColor Green
Write-Host "停止服务：       .\stop.ps1" -ForegroundColor Green
Write-Host ""
Write-Host "公网部署前仍需在反向代理上完成：TLS 证书、域名与 CORS_ORIGINS 收敛。" -ForegroundColor Yellow

if (-not $NoBrowser) {
    Start-Process "http://127.0.0.1:$Port/"
}
