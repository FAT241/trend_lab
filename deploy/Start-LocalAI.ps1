param(
    [string]$RuntimePath = (Join-Path $PSScriptRoot '..\..\..\work\ollama\ollama.exe'),
    [string]$ModelsPath = (Join-Path $PSScriptRoot '..\..\..\work\ollama-models'),
    [string]$BindAddress = '192.168.242.1:11434'
)
$ErrorActionPreference = 'Stop'
$mutex = [System.Threading.Mutex]::new($false, 'Local\TrendLabLocalAI')
if (-not $mutex.WaitOne(0)) { exit 0 }
try {
    $runtimeFile = (Resolve-Path -LiteralPath $RuntimePath).Path
    $modelDirectory = [System.IO.Path]::GetFullPath($ModelsPath)
    $logDirectory = Join-Path (Split-Path $modelDirectory -Parent) 'host-logs'
    New-Item -ItemType Directory -Force -Path $logDirectory | Out-Null
    $env:OLLAMA_HOST = $BindAddress
    $env:OLLAMA_MODELS = $modelDirectory
    $env:OLLAMA_NUM_PARALLEL = '1'
    $env:OLLAMA_MAX_LOADED_MODELS = '1'
    $env:OLLAMA_KEEP_ALIVE = '5m'
    $env:OLLAMA_NO_CLOUD = '1'
    $failures = 0
    while ($true) {
        try {
            Invoke-RestMethod -Uri "http://$BindAddress/api/version" -TimeoutSec 5 | Out-Null
            $failures = 0
        } catch {
            $failures++
            # Restart only this project's executable, never another Ollama install.
            $existing = Get-CimInstance Win32_Process -Filter "name = 'ollama.exe'" | Where-Object {
                $_.ExecutablePath -eq $runtimeFile -and $_.CommandLine -match ' serve'
            }
            if ($existing -and $failures -ge 3) {
                $existing | ForEach-Object { Stop-Process -Id $_.ProcessId -ErrorAction SilentlyContinue }
                Start-Sleep -Seconds 3
                $existing = $null
                $failures = 0
            }
            if (-not $existing) {
                Start-Process -FilePath $runtimeFile -ArgumentList 'serve' -WindowStyle Hidden `
                    -RedirectStandardOutput (Join-Path $logDirectory 'ollama-stdout.log') `
                    -RedirectStandardError (Join-Path $logDirectory 'ollama-stderr.log')
            }
        }
        Start-Sleep -Seconds 30
    }
} finally {
    $mutex.ReleaseMutex()
    $mutex.Dispose()
}
