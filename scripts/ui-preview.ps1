param([ValidateSet('start', 'stop', 'status', 'logs', 'check')][string]$Action = 'start')
$ErrorActionPreference = 'Stop'
$repoRoot = Split-Path -Parent $PSScriptRoot
Push-Location $repoRoot
try {
    if ($Action -eq 'check') {
        & npm.cmd --prefix frontend run build
        if ($LASTEXITCODE) { throw 'Frontend build failed.' }
        & node --test tests/transfer_ui.test.cjs tests/regrade_ui.test.cjs
        if ($LASTEXITCODE) { throw 'UI checks failed.' }
        & "$repoRoot/.venv/Scripts/python.exe" -m pytest tests/test_transfer_summary.py tests/test_transfer_search.py tests/test_transfer_workspace.py -q
        if ($LASTEXITCODE) { throw 'API checks failed.' }
        return
    }
    if ($Action -eq 'start') {
        $health = Invoke-RestMethod -Uri 'http://127.0.0.1:8506/health' -TimeoutSec 5
        if (-not $health.database_read_only) { throw 'The QA development connection must be read-only.' }
        & docker compose --env-file deploy/ui-preview.defaults -f compose.ui-dev.yaml up -d --build
        if ($LASTEXITCODE) { throw 'Docker preview startup failed.' }
        Write-Host 'Docker preview: http://127.0.0.1:5175/transfer-preview.html'
    } elseif ($Action -eq 'stop') {
        & docker compose --env-file deploy/ui-preview.defaults -f compose.ui-dev.yaml down
    } elseif ($Action -eq 'logs') {
        & docker compose --env-file deploy/ui-preview.defaults -f compose.ui-dev.yaml logs --tail 100 frontend
    } else {
        & docker compose --env-file deploy/ui-preview.defaults -f compose.ui-dev.yaml ps
    }
    if ($LASTEXITCODE) { throw "Docker preview action failed: $Action" }
} finally { Pop-Location }
