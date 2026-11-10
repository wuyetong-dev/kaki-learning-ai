param([switch]$Quiet)

$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
$PidFile = Join-Path $Root '.runtime\processes.json'

function Stop-SavedProcessTree([int]$RootProcessId) {
    $ordered = New-Object System.Collections.Generic.List[int]
    $queue = New-Object System.Collections.Generic.Queue[int]
    $queue.Enqueue($RootProcessId)
    while ($queue.Count -gt 0) {
        $currentId = $queue.Dequeue()
        $ordered.Add($currentId)
        Get-CimInstance Win32_Process -Filter "ParentProcessId=$currentId" -ErrorAction SilentlyContinue | ForEach-Object {
            $queue.Enqueue([int]$_.ProcessId)
        }
    }
    for ($index = $ordered.Count - 1; $index -ge 0; $index--) {
        Stop-Process -Id $ordered[$index] -Force -ErrorAction SilentlyContinue
    }
}

if (Test-Path -LiteralPath $PidFile) {
    try {
        $saved = Get-Content -LiteralPath $PidFile -Raw | ConvertFrom-Json
        @($saved.backend, $saved.frontend) | Where-Object { $_ } | ForEach-Object {
            Stop-SavedProcessTree ([int]$_)
        }
    }
    finally { Remove-Item -LiteralPath $PidFile -Force -ErrorAction SilentlyContinue }
}

# 记录下来的 PID 不一定是真正占着端口的那一个：venv 的 python.exe 会再拉起一个基础
# 解释器进程，而 Start-Process 记下的可能是更外层、已经退出的壳。2026-09-23 就踩到了：
# stop.ps1 报告成功，昨天 23:02 起的后端却一直占着 8001，于是重启后跑的还是旧代码，
# 一次验证白做。所以按端口再兜一次底——这两个端口本来就是这个包自己的。
function Stop-PortListener([int]$Port) {
    $listeners = Get-NetTCPConnection -State Listen -LocalPort $Port -ErrorAction SilentlyContinue
    foreach ($listener in $listeners) {
        if ($listener.OwningProcess -and $listener.OwningProcess -ne $PID) {
            Stop-SavedProcessTree ([int]$listener.OwningProcess)
        }
    }
}

foreach ($port in @(8001, 5174)) {
    Stop-PortListener $port
}

if (-not $Quiet) { Write-Host 'Services started by this package have stopped.' }
