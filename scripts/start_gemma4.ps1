param(
    [string]$InstallDir = $env:GEMMA4_HOME
)

$ErrorActionPreference = 'Stop'
if (!$InstallDir) {
    $repoRoot = Split-Path $PSScriptRoot -Parent
    $InstallDir = Join-Path $repoRoot 'models\Gemma4-Libre-Library'
    $legacyDir = Join-Path (Split-Path $repoRoot -Parent) 'Gemma4-Libre-Library'
    if (!(Test-Path -LiteralPath $InstallDir) -and (Test-Path -LiteralPath $legacyDir -PathType Container)) {
        $InstallDir = $legacyDir
    }
}
$InstallDir = [System.IO.Path]::GetFullPath($InstallDir)
$server = Join-Path $InstallDir 'runtime\llama-server.exe'
$model = Join-Path $InstallDir 'gemma-4-E4B_q4_0-it.gguf'
$draftModel = Join-Path $InstallDir 'gemma-4-E4B-it-qat-q4_0-assistant.gguf'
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

function Start-GemmaServer([string[]]$serverArgs, [string]$logPath) {
    $process = Start-Process -FilePath $server -ArgumentList $serverArgs -WorkingDirectory (Split-Path $server) `
        -WindowStyle Hidden -RedirectStandardOutput (Join-Path $InstallDir 'llama-server.out.log') `
        -RedirectStandardError $logPath -PassThru

    $deadline = [DateTime]::UtcNow.AddSeconds(90)
    while ([DateTime]::UtcNow -lt $deadline) {
        if ($process.HasExited) {
            throw "Gemma exited with code $($process.ExitCode). See $logPath."
        }
        if (Test-GemmaReady) {
            return
        }
        Start-Sleep -Milliseconds 500
    }
    if (!$process.HasExited) {
        Stop-Process -InputObject $process
        $process.WaitForExit()
    }
    throw "Gemma did not become ready within 90 seconds. See $logPath."
}

if (Test-GemmaReady) {
    Write-Host '[OK] Gemma 4 E4B is already running.'
    exit 0
}
if (Get-NetTCPConnection -State Listen -LocalPort 8091 -ErrorAction SilentlyContinue) {
    throw 'Port 8091 is already listening. Check the server on that port before starting Gemma.'
}
if (!(Test-Path -LiteralPath $server -PathType Leaf) -or !(Test-Path -LiteralPath $model -PathType Leaf)) {
    throw "Expected the Gemma model and llama.cpp CUDA runtime in $InstallDir."
}

$serverArgs = @(
    '-m', ('"{0}"' -f $model), '--device', 'CUDA0',
    '--host', '127.0.0.1', '--port', '8091', '--alias', $alias,
    '-c', '8192', '-np', '1', '-b', '256', '-ub', '128', '-t', '6', '-tb', '6',
    '--fit', 'on', '--fit-target', '384', '--reasoning', 'off', '--no-ui',
    '--cors-origins', 'http://127.0.0.1:8091'
)
if (Test-Path -LiteralPath $draftModel -PathType Leaf) {
    $draftArgs = @('--spec-type', 'draft-mtp', '--spec-draft-model', ('"{0}"' -f $draftModel), '--spec-draft-n-max', '2')
    try {
        Write-Host '[*] Loading Gemma 4 E4B with speculative decoding for TARS...'
        Start-GemmaServer ($serverArgs + $draftArgs) (Join-Path $InstallDir 'llama-server-draft.log')
        Write-Host '[OK] Gemma 4 E4B is ready with speculative decoding.'
        exit 0
    } catch {
        Write-Warning "Speculative decoding startup failed. $($_.Exception.Message) Retrying with the main model."
    }
}

Write-Host '[*] Loading Gemma 4 E4B for TARS...'
Start-GemmaServer $serverArgs $log
Write-Host '[OK] Gemma 4 E4B is ready for TARS.'
