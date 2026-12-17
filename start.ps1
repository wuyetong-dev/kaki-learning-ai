[CmdletBinding()]
param(
    [switch] $NoBrowser,
    [switch] $Isolated
)
$ErrorActionPreference = 'Stop'
$webPort = if ($Isolated) { 5175 } else { 5174 }
$apiPort = if ($Isolated) { 18002 } else { 8001 }
$runtime = Join-Path $PSScriptRoot '.runtime'
$python = Join-Path $PSScriptRoot '.venv311\Scripts\python.exe'
$web = Join-Path $PSScriptRoot 'frontend'
$service = Join-Path $PSScriptRoot 'backend'
$node = (Get-Command node.exe).Source
$null = New-Item -Path $runtime -ItemType Directory -Force

function Probe([int] $Port) {
    try {
        return Invoke-RestMethod "http://127.0.0.1:$Port/api/health" -TimeoutSec 2
    } catch { return $null }
}
function InUse([int] $Port) {
    return $Port -in [Net.NetworkInformation.IPGlobalProperties]::GetIPGlobalProperties().GetActiveTcpListeners().Port
}
function Ready([int] $Port) {
    $check = Probe $Port
    return ($check.version -eq 'kaki-edu-2' -and $check.isolated -eq $Isolated.IsPresent)
}
function RunLocal($Name, $Directory, $Executable, $Arguments, [int] $Port) {
    if (InUse $Port) {
        if (Ready $Port) { return }
        throw "Port $Port is in use by another service"
    }
    $log = Join-Path $runtime "kaki-$Name-$Port"
    $process = Start-Process -FilePath $Executable -ArgumentList $Arguments -WorkingDirectory $Directory -WindowStyle Hidden -PassThru -RedirectStandardOutput "$log.out.log" -RedirectStandardError "$log.err.log"
    for ($try = 0; $try -lt 80; $try++) {
        Start-Sleep -Milliseconds 300
        if ($process.HasExited) { break }
        if ((InUse $Port) -and (Ready $Port)) { return }
    }
    throw "Startup failed. Check $log.err.log"
}

# Keep an earlier running classroom intact when opening this version.
if (!$Isolated) {
    if ((InUse 18001) -and (Ready 18001)) { $apiPort = 18001 }
    elseif ((InUse 8001) -and !(Ready 8001)) { $apiPort = 18001 }
}
$env:KAKI_API_PORT = "$apiPort"
if ($Isolated) { $env:KAKI_DATA_DIR = Join-Path $runtime 'edu-test' }
else { $env:KAKI_DATA_DIR = $null }
RunLocal 'api' $service $python "-B -m uvicorn app_edu:app --host 127.0.0.1 --port $apiPort --no-access-log" $apiPort
RunLocal 'web' $web $node "node_modules/vite/bin/vite.js --host 127.0.0.1 --port $webPort --strictPort" $webPort
$url = "http://127.0.0.1:$webPort/darya"
Write-Output "kaki-edu-2 $url (backend $apiPort)"
if (!$NoBrowser) { Start-Process $url }
