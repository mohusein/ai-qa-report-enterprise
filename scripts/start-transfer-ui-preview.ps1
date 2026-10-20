$ErrorActionPreference = 'Stop'
$repoRoot = Split-Path -Parent $PSScriptRoot
$env:VITE_API_PROXY_TARGET = 'http://127.0.0.1:8506'
$apiProcess = $null
try {
    $health = Invoke-RestMethod -Uri 'http://127.0.0.1:8506/health' -TimeoutSec 3
    if (-not $health.database_read_only) { throw 'The existing connection is not read-only.' }
} catch {
    $apiProcess = Start-Process -FilePath "$repoRoot/.venv/Scripts/python.exe" -ArgumentList @('scripts/transfer_preview_tunnel.py') -WorkingDirectory $repoRoot -WindowStyle Hidden -PassThru
}
try {
    Write-Host 'Transfer QA preview: http://localhost:5174/transfer-preview.html'
    Write-Host 'Actual QA call data through the isolated read-only development service. Press Ctrl+C to stop.'
    & npm.cmd --prefix "$repoRoot/frontend" run dev -- --host 127.0.0.1 --port 5174 --strictPort
} finally {
    if ($apiProcess) { Stop-Process -Id $apiProcess.Id -ErrorAction SilentlyContinue }
    Remove-Item Env:VITE_API_PROXY_TARGET -ErrorAction SilentlyContinue
}
