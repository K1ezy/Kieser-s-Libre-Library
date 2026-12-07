param(
    [string]$InstallDir = $env:GEMMA4_HOME
)

$ErrorActionPreference = 'Stop'
if (!$InstallDir) {
    $InstallDir = Join-Path (Split-Path (Split-Path $PSScriptRoot -Parent) -Parent) 'Gemma4-Libre-Library'
}
$InstallDir = [System.IO.Path]::GetFullPath($InstallDir)
$server = Join-Path $InstallDir 'runtime\llama-server.exe'
$model = Join-Path $InstallDir 'gemma-4-E4B_q4_0-it.gguf'
$log = Join-Path $InstallDir 'llama-server.log'
$alias = 'libre-gemma4-e4b'
$modelList = 'http://127.0.0.1:8091/v1/models'

function Test-GemmaReady {
    try {
        $response = Invoke-RestMethod -Uri $modelList -TimeoutSec 2
        return $response.data.id -contains $alias
    } catch {
        return $false
    }
}

if (!(Test-GemmaReady)) {
    if (Get-NetTCPConnection -State Listen -LocalPort 8091 -ErrorAction SilentlyContinue) {
        throw 'Port 8091 is already listening. Check the server on that port before starting Gemma.'
    }
    if (!(Test-Path -LiteralPath $server -PathType Leaf) -or !(Test-Path -LiteralPath $model -PathType Leaf)) {
        throw "Expected the Gemma model and llama.cpp CUDA runtime in $InstallDir."
    }

    Write-Host '[*] Loading Gemma 4 E4B for TARS...'
    $serverArgs = @(
        '-m', ('"{0}"' -f $model), '--device', 'CUDA0',
        '--host', '127.0.0.1', '--port', '8091', '--alias', $alias,
        '-c', '8192', '-np', '1', '-b', '256', '-ub', '128', '-t', '6', '-tb', '6',
        '--fit', 'on', '--fit-target', '384', '--reasoning', 'off', '--no-ui',
        '--cors-origins', 'http://127.0.0.1:8091'
    )
    $process = Start-Process -FilePath $server -ArgumentList $serverArgs -WorkingDirectory (Split-Path $server) `
        -WindowStyle Hidden -RedirectStandardOutput (Join-Path $InstallDir 'llama-server.out.log') `
        -RedirectStandardError $log -PassThru

    $deadline = [DateTime]::UtcNow.AddSeconds(90)
    while ([DateTime]::UtcNow -lt $deadline) {
        if ($process.HasExited) {
            throw "Gemma exited with code $($process.ExitCode). See $log."
        }
        if (Test-GemmaReady) {
            Write-Host '[OK] Gemma 4 E4B is ready for TARS.'
            exit 0
        }
        Start-Sleep -Milliseconds 500
    }
    if (!$process.HasExited) { Stop-Process -InputObject $process -ErrorAction SilentlyContinue }
    throw "Gemma did not become ready within 90 seconds. See $log."
}

Write-Host '[OK] Gemma 4 E4B is already running.'
