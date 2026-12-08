[CmdletBinding()]
param(
    [string]$LanIP,
    [ValidateRange(1024, 65535)][int]$WebPort = 5173,
    [ValidateRange(1024, 65535)][int]$ApiPort = 8000,
    [switch]$CheckOnly
)

$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
$projectRoot = $PSScriptRoot
$children = [System.Collections.Generic.List[System.Diagnostics.Process]]::new()
$environmentBefore = @{}
$logDirectory = $null

function Assert-PortAvailable([int]$Port) {
    if (Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue) {
        throw "Port $Port is already in use. Stop that service or choose another port."
    }
}

function Start-ServiceProcess([string]$Name, [string]$Directory, [string]$Command) {
    $source = @'
$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath '{0}'
{1}
exit $LASTEXITCODE
'@ -f $Directory.Replace("'", "''"), $Command
    $encoded = [Convert]::ToBase64String([Text.Encoding]::Unicode.GetBytes($source))
    $arguments = @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-EncodedCommand', $encoded)
    $process = Start-Process -FilePath $powershellPath -ArgumentList $arguments -WindowStyle Hidden -PassThru -RedirectStandardOutput (Join-Path $logDirectory "$Name.out.log") -RedirectStandardError (Join-Path $logDirectory "$Name.err.log")
    $children.Add($process)
    Write-Host "Started $Name (PID $($process.Id))."
}

function Assert-ServicesRunning {
    foreach ($process in $children) {
        $process.Refresh()
        if ($process.HasExited) {
            throw "Service process $($process.Id) exited with code $($process.ExitCode). Logs are in $logDirectory"
        }
    }
}

function Wait-Endpoint([string]$Url) {
    $deadline = (Get-Date).AddSeconds(60)
    do {
        Assert-ServicesRunning
        try {
            $response = Invoke-WebRequest -Uri $Url -UseBasicParsing -TimeoutSec 2
            if ($response.StatusCode -eq 200) { return }
        } catch {
            # Startup can take a few seconds.
        }
        Start-Sleep -Milliseconds 300
    } while ((Get-Date) -lt $deadline)
    throw "Startup timed out at $Url. Logs are in $logDirectory"
}

try {
    if ($env:OS -ne 'Windows_NT') { throw 'This launcher requires Windows PowerShell.' }
    if ($WebPort -eq $ApiPort) { throw 'WebPort and ApiPort must be different.' }
    if (-not (Test-Path -LiteralPath (Join-Path $projectRoot '.env'))) {
        throw 'Create and configure the project .env file before starting.'
    }
    $uvPath = (Get-Command uv -ErrorAction Stop).Source.Replace("'", "''")
    $npmPath = (Get-Command npm.cmd -ErrorAction Stop).Source.Replace("'", "''")
    $powershellPath = (Get-Command powershell.exe -ErrorAction Stop).Source
    if (-not (Test-Path -LiteralPath (Join-Path $projectRoot 'frontend/node_modules'))) {
        throw 'Frontend dependencies are missing. Run npm ci in frontend first.'
    }
    if (-not $LanIP) {
        $addresses = @(
            Get-NetIPConfiguration |
                Where-Object { $_.NetAdapter.Status -eq 'Up' -and $_.IPv4DefaultGateway } |
                ForEach-Object { $_.IPv4Address.IPAddress } |
                Where-Object { $_ -match '^(10\.|192\.168\.|172\.(1[6-9]|2[0-9]|3[01])\.)' } |
                Select-Object -Unique
        )
        if ($addresses.Count -ne 1) {
            throw 'Unable to select one LAN address. Run .\start.ps1 -LanIP <your-LAN-IPv4>.'
        }
        $LanIP = $addresses[0]
    }
    $parsedIP = [System.Net.IPAddress]::Parse($LanIP)
    if ($parsedIP.AddressFamily -ne [System.Net.Sockets.AddressFamily]::InterNetwork -or
        $LanIP -notmatch '^(10\.|192\.168\.|172\.(1[6-9]|2[0-9]|3[01])\.)') {
        throw 'LanIP must be a LAN IPv4 address in 10.x, 172.16-31.x or 192.168.x.'
    }
    if (-not (Get-NetIPAddress -AddressFamily IPv4 -IPAddress $LanIP -ErrorAction SilentlyContinue)) {
        throw "LAN address $LanIP is not assigned to this computer."
    }
    Assert-PortAvailable $WebPort
    Assert-PortAvailable $ApiPort
    $siteUrl = 'http://{0}:{1}' -f $LanIP, $WebPort
    $runtimeEnvironment = @{
        APP_ENV = 'development'
        API_HOST = '127.0.0.1'
        API_PORT = "$ApiPort"
        PUBLIC_BASE_URL = $siteUrl
        CAREERAGENT_API_TARGET = "http://127.0.0.1:$ApiPort"
    }
    foreach ($key in $runtimeEnvironment.Keys) {
        $environmentBefore[$key] = [Environment]::GetEnvironmentVariable($key, 'Process')
        [Environment]::SetEnvironmentVariable($key, $runtimeEnvironment[$key], 'Process')
    }
    Push-Location (Join-Path $projectRoot 'backend')
    try {
        $check = & $uvPath run --locked python -m app.release_check 2>&1
        if ($LASTEXITCODE -ne 0) {
            throw "Dependency check failed. Start PostgreSQL, Redis and object storage using the settings in .env. $check"
        }
    } finally {
        Pop-Location
    }
    Write-Host "Dependencies ready. LAN address: $siteUrl"
    if ($CheckOnly) { return }
    $logDirectory = Join-Path ([IO.Path]::GetTempPath()) ("CareerAgent-" + [guid]::NewGuid().ToString('N'))
    $null = New-Item -ItemType Directory -Path $logDirectory
    $backend = Join-Path $projectRoot 'backend'
    Start-ServiceProcess 'api' $backend "& '$uvPath' run --locked python -m app"
    Wait-Endpoint "http://127.0.0.1:$ApiPort/health/ready"
    Start-ServiceProcess 'worker' $backend "& '$uvPath' run --locked python -m app.research_runtime worker"
    Start-ServiceProcess 'scheduler' $backend "& '$uvPath' run --locked python -m app.research_runtime scheduler"
    Start-ServiceProcess 'web' (Join-Path $projectRoot 'frontend') "& '$npmPath' run dev -- --host 0.0.0.0 --port $WebPort"
    Wait-Endpoint "http://127.0.0.1:$WebPort/api/v1/status"
    Write-Host ""
    Write-Host "CareerAgent is ready: $siteUrl" -ForegroundColor Green
    Write-Host "Use this URL on every device, including this computer."
    Write-Host "Logs: $logDirectory"
    Write-Host "Keep this terminal open. Press Ctrl+C to stop these services."
    while ($true) {
        Assert-ServicesRunning
        Start-Sleep -Seconds 1
    }
} finally {
    foreach ($process in $children) {
        $process.Refresh()
        if (-not $process.HasExited) {
            & taskkill.exe /PID $process.Id /T /F 2>$null | Out-Null
        }
        $process.Dispose()
    }
    foreach ($key in $environmentBefore.Keys) {
        [Environment]::SetEnvironmentVariable($key, $environmentBefore[$key], 'Process')
    }
}
