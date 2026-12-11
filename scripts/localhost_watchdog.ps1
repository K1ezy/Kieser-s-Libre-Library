param(
    [Parameter(Mandatory = $true)]
    [string]$RepoRoot,
    [string]$UseNgrok = '1',
    [int]$IntervalSeconds = 15
)

$ErrorActionPreference = 'SilentlyContinue'
$RepoRoot = [System.IO.Path]::GetFullPath($RepoRoot)
$LogDir = Join-Path $RepoRoot 'logs'
if (!(Test-Path -LiteralPath $LogDir)) {
    New-Item -ItemType Directory -Force -Path $LogDir | Out-Null
}
$LogFile = Join-Path $LogDir 'watchdog.log'
$CtlScript = Join-Path $RepoRoot 'scripts\localhost_ctl.ps1'
$WatchNgrok = ($UseNgrok -eq '1' -or $UseNgrok -eq 'true' -or $UseNgrok -eq 'True')

function Write-WatchLog([string]$Message) {
    $ts = (Get-Date).ToString('yyyy-MM-dd HH:mm:ss')
    Add-Content -LiteralPath $LogFile -Value "[$ts] $Message"
}

# Keep Windows system awake while plugged in during unattended demos (display may still sleep).
try {
    Add-Type -Namespace LibreWatchdog -Name NativePower -MemberDefinition @'
[System.Runtime.InteropServices.DllImport("kernel32.dll", CharSet = System.Runtime.InteropServices.CharSet.Auto, SetLastError = true)]
public static extern uint SetThreadExecutionState(uint esFlags);
'@
} catch {
    # Type may already exist in session
}

$ES_CONTINUOUS = [uint32]'0x80000000'
$ES_SYSTEM_REQUIRED = [uint32]'0x00000001'
$KEEP_AWAKE_FLAGS = $ES_CONTINUOUS -bor $ES_SYSTEM_REQUIRED

function Set-SystemKeepAwake {
    try {
        [void][LibreWatchdog.NativePower]::SetThreadExecutionState($KEEP_AWAKE_FLAGS)
    } catch {
    }
}

function Test-ServerHealthy {
    try {
        $resp = Invoke-WebRequest -Uri 'http://127.0.0.1:8080/healthz' -TimeoutSec 3 -UseBasicParsing
        return ($resp.StatusCode -eq 200)
    } catch {
        return $false
    }
}

function Test-NgrokHealthy {
    try {
        $data = Invoke-RestMethod -Uri 'http://127.0.0.1:4040/api/tunnels' -TimeoutSec 3
        return ($null -ne $data.tunnels -and $data.tunnels.Count -gt 0)
    } catch {
        return $false
    }
}

Set-SystemKeepAwake
Write-WatchLog "Watchdog started (PID=$PID, UseNgrok=$WatchNgrok, Interval=${IntervalSeconds}s, KeepAwake=ON)."

$serverFails = 0
$ngrokFails = 0

while ($true) {
    Start-Sleep -Seconds $IntervalSeconds
    Set-SystemKeepAwake

    if (Test-ServerHealthy) {
        $serverFails = 0
    } else {
        $serverFails += 1
        Write-WatchLog "Server healthz check failed ($serverFails/2)."
        if ($serverFails -ge 2) {
            Write-WatchLog "Recovering Libre-Library web server..."
            & powershell.exe -NoProfile -ExecutionPolicy Bypass -File $CtlScript recover-server *>> $LogFile
            $serverFails = 0
        }
    }

    if ($WatchNgrok) {
        if (Test-NgrokHealthy) {
            $ngrokFails = 0
        } else {
            $ngrokFails += 1
            Write-WatchLog "Ngrok tunnel check failed ($ngrokFails/2)."
            if ($ngrokFails -ge 2) {
                Write-WatchLog "Recovering Ngrok tunnel..."
                & powershell.exe -NoProfile -ExecutionPolicy Bypass -File $CtlScript recover-ngrok *>> $LogFile
                $ngrokFails = 0
            }
        }
    }
}
