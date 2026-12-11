$ErrorActionPreference = 'Stop'

# Parse flexible CLI arguments so `start_app.bat`, `start_app.bat status`,
# `start_app.bat stop`, `start_app.bat restart`, `start_app.bat --local`, etc. all work.
$Action = 'start'
$UseNgrok = $true
$UseWatchdog = $true

foreach ($arg in $args) {
    $low = ([string]$arg).Trim().ToLowerInvariant()
    switch ($low) {
        'start'          { $Action = 'start' }
        'restart'        { $Action = 'restart' }
        'stop'           { $Action = 'stop' }
        'status'         { $Action = 'status' }
        'recover-server' { $Action = 'recover-server' }
        'recover-ngrok'  { $Action = 'recover-ngrok' }
        '--local'        { $UseNgrok = $false }
        '-local'         { $UseNgrok = $false }
        '--no-ngrok'     { $UseNgrok = $false }
        '-nongrok'       { $UseNgrok = $false }
        '--no-watchdog'  { $UseWatchdog = $false }
        '-nowatchdog'    { $UseWatchdog = $false }
    }
}

$RepoRoot = [System.IO.Path]::GetFullPath((Split-Path $PSScriptRoot -Parent))
Set-Location -LiteralPath $RepoRoot

$LogDir = Join-Path $RepoRoot 'logs'
if (!(Test-Path -LiteralPath $LogDir)) {
    New-Item -ItemType Directory -Force -Path $LogDir | Out-Null
}
$ServerLog = Join-Path $LogDir 'server.log'
$NgrokLog = Join-Path $LogDir 'ngrok.log'
$PidFile = Join-Path $LogDir 'runtime_pids.json'
$PyExe = Join-Path $RepoRoot '.venv\Scripts\python.exe'
$NgrokExe = Join-Path $RepoRoot 'ngrok.exe'
$EnvFile = Join-Path $RepoRoot '.env'
$WatchdogScript = Join-Path $RepoRoot 'scripts\localhost_watchdog.ps1'

function Get-DotEnvValue([string]$Key) {
    if (!(Test-Path -LiteralPath $EnvFile)) { return '' }
    foreach ($line in (Get-Content -LiteralPath $EnvFile -ErrorAction SilentlyContinue)) {
        $trimmed = $line.Trim()
        if (!$trimmed -or $trimmed.StartsWith('#')) { continue }
        $idx = $trimmed.IndexOf('=')
        if ($idx -lt 1) { continue }
        $k = $trimmed.Substring(0, $idx).Trim()
        if ($k -ieq $Key) {
            return $trimmed.Substring($idx + 1).Trim().Trim('"').Trim("'")
        }
    }
    return ''
}

function Start-DetachedCommand([string]$CommandLine) {
    $res = Invoke-CimMethod -ClassName Win32_Process -MethodName Create -Arguments @{
        CommandLine      = $CommandLine
        CurrentDirectory = $RepoRoot
    }
    if ($null -eq $res -or $res.ReturnValue -ne 0) {
        throw "Failed to launch detached process (Win32_Process.Create code=$($res.ReturnValue))."
    }
    return [int]$res.ProcessId
}

function Get-ListeningPid([int]$Port) {
    try {
        $conn = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue | Select-Object -First 1
        if ($conn -and $conn.OwningProcess) {
            return [int]$conn.OwningProcess
        }
    } catch {
    }
    return $null
}

function Test-TcpPort([int]$Port) {
    return ($null -ne (Get-ListeningPid $Port))
}

function Test-ServerHealthy {
    try {
        $resp = Invoke-WebRequest -Uri 'http://127.0.0.1:8080/healthz' -TimeoutSec 2 -UseBasicParsing
        return ($resp.StatusCode -eq 200)
    } catch {
        return $false
    }
}

function Get-NgrokPublicUrl {
    try {
        $data = Invoke-RestMethod -Uri 'http://127.0.0.1:4040/api/tunnels' -TimeoutSec 2
        if ($data.tunnels -and $data.tunnels.Count -gt 0) {
            return [string]$data.tunnels[0].public_url
        }
    } catch {
    }
    return ''
}

function Test-GemmaHealthy {
    try {
        $data = Invoke-RestMethod -Uri 'http://127.0.0.1:8091/v1/models' -TimeoutSec 2
        return ($null -ne $data.data -and $data.data.Count -gt 0)
    } catch {
        return $false
    }
}

function Get-WatchdogPids {
    try {
        $procs = Get-CimInstance Win32_Process -Filter "Name='powershell.exe' OR Name='pwsh.exe'" -ErrorAction SilentlyContinue
        return @($procs | Where-Object { $_.CommandLine -like '*localhost_watchdog.ps1*' } | ForEach-Object { [int]$_.ProcessId })
    } catch {
        return @()
    }
}

function Stop-ProcessSafe([int]$ProcId) {
    if ($ProcId -le 0) { return }
    try {
        Stop-Process -Id $ProcId -Force -ErrorAction SilentlyContinue
    } catch {
    }
}

function Stop-Watchdog {
    foreach ($wpid in (Get-WatchdogPids)) {
        Stop-ProcessSafe $wpid
    }
}

function Stop-Ngrok {
    Get-Process -Name 'ngrok' -ErrorAction SilentlyContinue | ForEach-Object {
        Stop-ProcessSafe $_.Id
    }
}

function Stop-WebServer {
    $listenPid = Get-ListeningPid 8080
    if ($listenPid) { Stop-ProcessSafe $listenPid }
    if (Test-Path -LiteralPath $PidFile) {
        try {
            $saved = Get-Content -LiteralPath $PidFile -Raw | ConvertFrom-Json
            if ($saved.server_pid) { Stop-ProcessSafe ([int]$saved.server_pid) }
            if ($saved.server_wrapper_pid) { Stop-ProcessSafe ([int]$saved.server_wrapper_pid) }
        } catch {
        }
    }
    # Give OS a brief moment to release port 8080
    for ($i = 0; $i -lt 15; $i++) {
        if (!(Test-TcpPort 8080)) { break }
        Start-Sleep -Milliseconds 200
    }
}

function Stop-GemmaServer {
    $gemmaPid = Get-ListeningPid 8091
    if ($gemmaPid) { Stop-ProcessSafe $gemmaPid }
    Get-Process -Name 'llama-server' -ErrorAction SilentlyContinue | ForEach-Object {
        Stop-ProcessSafe $_.Id
    }
}

function Save-RuntimeState([hashtable]$State) {
    $State['updated_at'] = (Get-Date).ToString('o')
    $State | ConvertTo-Json -Depth 4 | Set-Content -LiteralPath $PidFile -Encoding UTF8
}

function Start-WebServer {
    if (!(Test-Path -LiteralPath $PyExe)) {
        throw "Virtual environment Python not found at $PyExe"
    }
    Stop-WebServer
    $cmd = "cmd.exe /d /c `"set PYTHONUTF8=1&& set ANONYMIZED_TELEMETRY=False&& set TOKENIZERS_PARALLELISM=false&& `"$PyExe`" main.py >> `"$ServerLog`" 2>&1`""
    $wrapperPid = Start-DetachedCommand $cmd
    $deadline = [DateTime]::UtcNow.AddSeconds(35)
    while ([DateTime]::UtcNow -lt $deadline) {
        if (Test-ServerHealthy) {
            $listenPid = Get-ListeningPid 8080
            return @{ server_pid = $listenPid; server_wrapper_pid = $wrapperPid }
        }
        Start-Sleep -Milliseconds 300
    }
    throw "Libre-Library did not become healthy on http://127.0.0.1:8080/healthz within 35s. Check $ServerLog"
}

function Start-NgrokTunnel {
    if (!(Test-Path -LiteralPath $NgrokExe)) {
        Write-Host '[INFO] ngrok.exe not found - skipping public tunnel.'
        return @{ ngrok_pid = $null; public_url = '' }
    }
    Stop-Ngrok
    $ngrokDomain = $env:NGROK_DOMAIN
    if (!$ngrokDomain) {
        $ngrokDomain = Get-DotEnvValue 'NGROK_DOMAIN'
    }
    if ($ngrokDomain) {
        $cmd = "`"$NgrokExe`" http 8080 --url $ngrokDomain --log `"$NgrokLog`""
    } else {
        $cmd = "`"$NgrokExe`" http 8080 --log `"$NgrokLog`""
    }
    $ngrokPid = Start-DetachedCommand $cmd
    $publicUrl = ''
    $deadline = [DateTime]::UtcNow.AddSeconds(15)
    while ([DateTime]::UtcNow -lt $deadline) {
        $publicUrl = Get-NgrokPublicUrl
        if ($publicUrl) { break }
        Start-Sleep -Milliseconds 300
    }
    if (!$publicUrl) {
        throw "Ngrok did not expose a tunnel on 127.0.0.1:4040 within 15s. Check $NgrokLog"
    }
    # Verify external reachability through ngrok
    $extOk = $false
    for ($i = 0; $i -lt 5; $i++) {
        & curl.exe -sf --max-time 6 -H "ngrok-skip-browser-warning: 1" "$publicUrl/healthz" *> $null
        if ($LASTEXITCODE -eq 0) {
            $extOk = $true
            break
        }
        Start-Sleep -Milliseconds 600
    }
    if (!$extOk) {
        Write-Host "[WARN] Ngrok tunnel registered ($publicUrl) but external /healthz probe timed out; check $NgrokLog."
    }
    return @{ ngrok_pid = $ngrokPid; public_url = $publicUrl }
}

function Start-WatchdogProcess([bool]$WatchNgrok) {
    Stop-Watchdog
    $flag = if ($WatchNgrok) { '1' } else { '0' }
    $cmd = "powershell.exe -NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File `"$WatchdogScript`" -RepoRoot `"$RepoRoot`" -UseNgrok $flag"
    return Start-DetachedCommand $cmd
}

function Show-Status {
    $mongoOk = Test-TcpPort 27017
    $gemmaOk = Test-GemmaHealthy
    $serverOk = Test-ServerHealthy
    $serverPid = Get-ListeningPid 8080
    $ngrokUrl = Get-NgrokPublicUrl
    $watchdogPids = Get-WatchdogPids

    Write-Host '==================================================='
    Write-Host '         Libre-Library Local Stack Status'
    Write-Host '==================================================='
    Write-Host ("MongoDB (27017)      : " + $(if ($mongoOk) { 'ONLINE' } else { 'OFFLINE' }))
    Write-Host ("Gemma 4 GPU (8091)   : " + $(if ($gemmaOk) { 'ONLINE' } else { 'OFFLINE' }))
    Write-Host ("Libre-Library (8080) : " + $(if ($serverOk) { "ONLINE (PID=$serverPid)" } else { 'OFFLINE' }))
    Write-Host ("Ngrok Tunnel (4040)  : " + $(if ($ngrokUrl) { "ONLINE ($ngrokUrl)" } else { 'OFFLINE' }))
    Write-Host ("Watchdog / KeepAwake : " + $(if ($watchdogPids.Count -gt 0) { "ACTIVE (PID=$($watchdogPids -join ','))" } else { 'STOPPED' }))
    Write-Host '==================================================='

    if ($mongoOk -and $serverOk) {
        exit 0
    }
    exit 1
}

switch ($Action) {
    'status' {
        Show-Status
    }
    'stop' {
        Write-Host '[*] Stopping Libre-Library watchdog, Ngrok, web server, and Gemma 4...'
        Stop-Watchdog
        Stop-Ngrok
        Stop-WebServer
        Stop-GemmaServer
        if (Test-Path -LiteralPath $PidFile) {
            Remove-Item -LiteralPath $PidFile -Force -ErrorAction SilentlyContinue
        }
        Write-Host '[OK] Local Libre-Library stack stopped (normal Windows sleep restored; MongoDB service kept running).'
        exit 0
    }
    'recover-server' {
        $srv = Start-WebServer
        Write-Host "[OK] Recovered Libre-Library server (PID=$($srv.server_pid))."
        exit 0
    }
    'recover-ngrok' {
        $ng = Start-NgrokTunnel
        Write-Host "[OK] Recovered Ngrok tunnel ($($ng.public_url))."
        exit 0
    }
    default {
        Write-Host '==================================================='
        Write-Host '        Starting Libre-Library (Detached)'
        Write-Host '==================================================='

        # 1. Stop any prior watchdog first so it doesn't interfere during restart
        Stop-Watchdog

        # 2. Ensure MongoDB is running
        if (!(Test-TcpPort 27017)) {
            Write-Host '[*] Starting MongoDB Windows service...'
            try {
                Start-Service -Name 'MongoDB' -ErrorAction SilentlyContinue
            } catch {
            }
            for ($i = 0; $i -lt 20; $i++) {
                if (Test-TcpPort 27017) { break }
                Start-Sleep -Milliseconds 300
            }
        }
        if (Test-TcpPort 27017) {
            Write-Host '[OK] MongoDB is online (127.0.0.1:27017).'
        } else {
            Write-Host '[ERROR] MongoDB is not listening on 127.0.0.1:27017.'
            exit 1
        }

        # 3. Ensure local GPU Gemma 4 E4B is running when configured
        $aiProvider = (Get-DotEnvValue 'AI_PROVIDER').ToLowerInvariant()
        $aiBase = (Get-DotEnvValue 'OPENAI_API_BASE').TrimEnd('/')
        $aiModel = Get-DotEnvValue 'OPENAI_MODEL'
        if ($aiProvider -eq 'openai' -and $aiBase -eq 'http://127.0.0.1:8091/v1' -and $aiModel -eq 'libre-gemma4-e4b') {
            $gemmaScript = Join-Path $RepoRoot 'scripts\start_gemma4.ps1'
            if (Test-Path -LiteralPath $gemmaScript) {
                & powershell.exe -NoProfile -ExecutionPolicy Bypass -File $gemmaScript
                if ($LASTEXITCODE -ne 0) {
                    Write-Host '[WARN] Gemma 4 startup returned non-zero; TARS AI may be unavailable.'
                }
            }
        }

        # 4. Launch detached Libre-Library web app
        Write-Host '[1/3] Starting Libre-Library web app on http://127.0.0.1:8080 ...'
        $srv = Start-WebServer
        Write-Host "[OK] Libre-Library is healthy (PID=$($srv.server_pid))."

        # 5. Launch detached Ngrok tunnel
        $ng = @{ ngrok_pid = $null; public_url = '' }
        if ($UseNgrok) {
            Write-Host '[2/3] Starting detached Ngrok HTTPS tunnel...'
            $ng = Start-NgrokTunnel
            if ($ng.public_url) {
                Write-Host "[OK] Ngrok tunnel online: $($ng.public_url)"
            }
        } else {
            Write-Host '[2/3] Local-only mode: skipping Ngrok tunnel.'
        }

        # 6. Launch detached watchdog + keep-awake
        $watchdogPid = $null
        if ($UseWatchdog) {
            Write-Host '[3/3] Starting auto-restart watchdog + Windows keep-awake...'
            $watchdogPid = Start-WatchdogProcess ($UseNgrok -and [bool]$ng.public_url)
            Write-Host "[OK] Watchdog active (PID=$watchdogPid)."
        }

        Save-RuntimeState @{
            server_pid         = $srv.server_pid
            server_wrapper_pid = $srv.server_wrapper_pid
            ngrok_pid          = $ng.ngrok_pid
            watchdog_pid       = $watchdogPid
            public_url         = $ng.public_url
            local_url          = 'http://localhost:8080'
        }

        Write-Host ''
        Write-Host '==================================================='
        Write-Host '[ONLINE] Local access : http://localhost:8080'
        if ($ng.public_url) {
            Write-Host "[ONLINE] Public access: $($ng.public_url)"
        }
        Write-Host '[INFO]   Logs         : logs\server.log, logs\ngrok.log, logs\watchdog.log'
        Write-Host '[INFO]   Stop anytime : .\start_app.bat stop  (or double-click stop_app.bat)'
        Write-Host '==================================================='
        exit 0
    }
}
