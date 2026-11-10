param()

$ErrorActionPreference = 'Stop'
$Root = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..\..\..')).Path
$Python = Join-Path $Root '.venv311\Scripts\python.exe'
$EvidenceDir = if ($env:DARYA_PHASE36_EVIDENCE_DIR) {
    $env:DARYA_PHASE36_EVIDENCE_DIR
} else {
    Join-Path $Root 'codex_delivery\DARYA_PHASE_3_6_COMPETITION_EVALUATION_REPRODUCIBILITY\evidence'
}
$EvidenceDir = [IO.Path]::GetFullPath($EvidenceDir)
New-Item -ItemType Directory -Path $EvidenceDir -Force | Out-Null

function Get-UtcNow {
    return (Get-Date).ToUniversalTime().ToString('o')
}

function Get-Health([string]$Url) {
    $started = Get-UtcNow
    try {
        $response = Invoke-WebRequest -UseBasicParsing -Uri $Url -TimeoutSec 4
        return [ordered]@{ checked_at = $started; url = $Url; reachable = $true; http_status = [int]$response.StatusCode }
    } catch {
        $status = $null
        if ($_.Exception.Response -and $_.Exception.Response.StatusCode) {
            $status = [int]$_.Exception.Response.StatusCode
        }
        return [ordered]@{ checked_at = $started; url = $Url; reachable = $false; http_status = $status }
    }
}

function Wait-HealthDown([string]$Url, [int]$Seconds = 15) {
    $deadline = (Get-Date).AddSeconds($Seconds)
    do {
        $probe = Get-Health $Url
        if (-not $probe.reachable) { return $probe }
        Start-Sleep -Milliseconds 300
    } while ((Get-Date) -lt $deadline)
    return $probe
}

function Get-ListenerIdentity([int]$Port) {
    $listener = Get-NetTCPConnection -State Listen -LocalPort $Port -ErrorAction SilentlyContinue |
        Sort-Object OwningProcess |
        Select-Object -First 1
    if (-not $listener) {
        return [ordered]@{ port = $Port; present = $false }
    }
    $process = Get-CimInstance Win32_Process -Filter "ProcessId=$($listener.OwningProcess)" -ErrorAction Stop
    $createdValue = $process.CreationDate
    $createdDate = if ($createdValue -is [datetime]) {
        $createdValue
    } else {
        [Management.ManagementDateTimeConverter]::ToDateTime([string]$createdValue)
    }
    $created = $createdDate.ToUniversalTime().ToString('o')
    return [ordered]@{
        port = $Port
        present = $true
        pid = [int]$process.ProcessId
        parent_pid = [int]$process.ParentProcessId
        process_name = [string]$process.Name
        executable_path = [string]$process.ExecutablePath
        command_line = [string]$process.CommandLine
        creation_time_utc = $created
        identity = "$($process.ProcessId)|$created|$($process.ExecutablePath)"
    }
}

function Assert-NativeSuccess([string]$Name) {
    if ($LASTEXITCODE -ne 0) { throw "$Name failed with exit code $LASTEXITCODE" }
}

function Invoke-Reset([string]$Label, [System.Collections.ArrayList]$Operations) {
    $start = Get-UtcNow
    & $Python (Join-Path $Root 'backend\scripts\qa\reset_darya_phase3_6_demo.py')
    Assert-NativeSuccess "$Label reset"
    [void]$Operations.Add([ordered]@{
        name = "$Label demo reset"
        command = 'python backend/scripts/qa/reset_darya_phase3_6_demo.py'
        started_at = $start
        completed_at = Get-UtcNow
        exit_code = 0
    })
}

function Invoke-Browser([string]$Label, [System.Collections.ArrayList]$Operations) {
    $start = Get-UtcNow
    & $Python (Join-Path $Root 'backend\scripts\qa\run_darya_phase3_6_browser.py') --label $Label
    Assert-NativeSuccess "$Label browser journey"
    [void]$Operations.Add([ordered]@{
        name = "$Label browser journey"
        command = "python backend/scripts/qa/run_darya_phase3_6_browser.py --label $Label"
        started_at = $start
        completed_at = Get-UtcNow
        exit_code = 0
        evidence_file = "phase3-6-browser-$Label.json"
    })
}

function Same-Identity($Left, $Right) {
    return $Left.present -and $Right.present -and $Left.identity -eq $Right.identity
}

$operations = [System.Collections.ArrayList]::new()
$runStarted = Get-UtcNow
$preHealth = [ordered]@{
    backend = Get-Health 'http://127.0.0.1:8001/api/health'
    frontend = Get-Health 'http://127.0.0.1:5174/'
}
$preIdentity = [ordered]@{
    backend = Get-ListenerIdentity 8001
    frontend = Get-ListenerIdentity 5174
}

Invoke-Reset 'pre-restart' $operations
$preBrowserStarted = Get-UtcNow
Invoke-Browser 'pre-restart' $operations
$preBrowserCompleted = Get-UtcNow
$preAfterBrowser = [ordered]@{
    backend = Get-ListenerIdentity 8001
    frontend = Get-ListenerIdentity 5174
}

$stopStarted = Get-UtcNow
& (Join-Path $Root 'stop.ps1') -Quiet
[void]$operations.Add([ordered]@{
    name = 'stop frontend and backend process trees'
    command = '.\\stop.ps1 -Quiet'
    started_at = $stopStarted
    completed_at = Get-UtcNow
    exit_code = 0
})
$stoppedHealth = [ordered]@{
    backend = Wait-HealthDown 'http://127.0.0.1:8001/api/health'
    frontend = Wait-HealthDown 'http://127.0.0.1:5174/'
}

$startStarted = Get-UtcNow
& (Join-Path $Root 'start.ps1') -NoBrowser
[void]$operations.Add([ordered]@{
    name = 'start new frontend and backend processes'
    command = '.\\start.ps1 -NoBrowser'
    started_at = $startStarted
    completed_at = Get-UtcNow
    exit_code = 0
})
$postStartHealth = [ordered]@{
    backend = Get-Health 'http://127.0.0.1:8001/api/health'
    frontend = Get-Health 'http://127.0.0.1:5174/'
}
$postIdentity = [ordered]@{
    backend = Get-ListenerIdentity 8001
    frontend = Get-ListenerIdentity 5174
}

Invoke-Reset 'post-restart' $operations
$postBrowserStarted = Get-UtcNow
Invoke-Browser 'post-restart' $operations
$postBrowserCompleted = Get-UtcNow
$postAfterBrowser = [ordered]@{
    backend = Get-ListenerIdentity 8001
    frontend = Get-ListenerIdentity 5174
}
$finalHealth = [ordered]@{
    backend = Get-Health 'http://127.0.0.1:8001/api/health'
    frontend = Get-Health 'http://127.0.0.1:5174/'
}

$checks = [ordered]@{
    pre_health_up = $preHealth.backend.reachable -and $preHealth.frontend.reachable
    pre_browser_bound_to_pre_processes = (Same-Identity $preIdentity.backend $preAfterBrowser.backend) -and (Same-Identity $preIdentity.frontend $preAfterBrowser.frontend)
    health_was_down_after_stop = (-not $stoppedHealth.backend.reachable) -and (-not $stoppedHealth.frontend.reachable)
    backend_identity_changed = $preIdentity.backend.present -and $postIdentity.backend.present -and $preIdentity.backend.identity -ne $postIdentity.backend.identity
    frontend_identity_changed = $preIdentity.frontend.present -and $postIdentity.frontend.present -and $preIdentity.frontend.identity -ne $postIdentity.frontend.identity
    new_process_health_up = $postStartHealth.backend.reachable -and $postStartHealth.frontend.reachable
    post_browser_bound_to_new_processes = (Same-Identity $postIdentity.backend $postAfterBrowser.backend) -and (Same-Identity $postIdentity.frontend $postAfterBrowser.frontend)
    final_health_up = $finalHealth.backend.reachable -and $finalHealth.frontend.reachable
}

$screenshots = @()
foreach ($suffix in @('1600x1000','1440x900')) {
    $prePath = Join-Path $EvidenceDir "screenshots\pre-restart-physics-golden-$suffix.png"
    $postPath = Join-Path $EvidenceDir "screenshots\post-restart-physics-golden-$suffix.png"
    if ((Test-Path -LiteralPath $prePath) -and (Test-Path -LiteralPath $postPath)) {
        $preHash = (Get-FileHash -LiteralPath $prePath -Algorithm SHA256).Hash
        $postHash = (Get-FileHash -LiteralPath $postPath -Algorithm SHA256).Hash
        $screenshots += [ordered]@{
            viewport = $suffix
            pre_sha256 = $preHash
            post_sha256 = $postHash
            byte_identical = $preHash -eq $postHash
            restart_proof = $false
            note = 'Visual equality is recorded but is not used as process-restart evidence.'
        }
    }
}

$report = [ordered]@{
    contract_version = 'darya_phase3_6_restart_provenance_v1'
    generated_at = Get-UtcNow
    run_started_at = $runStarted
    run_completed_at = Get-UtcNow
    operation_receipts = $operations
    health_transition = [ordered]@{
        before_restart = $preHealth
        after_stop = $stoppedHealth
        after_new_processes_start = $postStartHealth
        after_post_restart_browser = $finalHealth
    }
    process_identity = [ordered]@{
        before_restart = $preIdentity
        after_pre_restart_browser = $preAfterBrowser
        after_restart = $postIdentity
        after_post_restart_browser = $postAfterBrowser
    }
    browser_binding = [ordered]@{
        pre_restart = [ordered]@{ started_at = $preBrowserStarted; completed_at = $preBrowserCompleted; process_identity_stable = $checks.pre_browser_bound_to_pre_processes }
        post_restart = [ordered]@{ started_at = $postBrowserStarted; completed_at = $postBrowserCompleted; process_identity_stable = $checks.post_browser_bound_to_new_processes; uses_new_backend_identity = $checks.backend_identity_changed; uses_new_frontend_identity = $checks.frontend_identity_changed }
    }
    screenshot_comparison = $screenshots
    screenshot_proof_policy = 'Screenshot identity is explicitly non-authoritative for restart provenance.'
    checks = $checks
    pass = -not ($checks.Values -contains $false)
}

$target = Join-Path $EvidenceDir 'phase3-6-restart-provenance.json'
$report | ConvertTo-Json -Depth 12 | Set-Content -LiteralPath $target -Encoding utf8
([ordered]@{
    contract_version = $report.contract_version
    generated_at = $report.generated_at
    checks = $report.checks
    pass = $report.pass
}) | ConvertTo-Json -Depth 8
Write-Output $target
if (-not $report.pass) { exit 1 }
