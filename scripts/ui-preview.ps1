param([ValidateSet('start', 'stop', 'status', 'logs', 'check')][string]$Action = 'start')
$ErrorActionPreference = 'Stop'
$repoRoot = Split-Path -Parent $PSScriptRoot
Push-Location $repoRoot
try {
    if ($Action -eq 'check') {
        & npm.cmd --prefix frontend run build
        if ($LASTEXITCODE) { throw 'Frontend build failed.' }
        & node --test tests/transfer_ui.test.cjs tests/regrade_ui.test.cjs tests/score_review_ui.test.cjs tests/tooltip_ui.test.cjs
        if ($LASTEXITCODE) { throw 'UI checks failed.' }
        & "$repoRoot/.venv/Scripts/python.exe" -m pytest tests/test_transfer_summary.py tests/test_transfer_search.py tests/test_transfer_workspace.py tests/test_score_review.py tests/test_speaker_roles.py tests/test_speaker_preview.py tests/test_transcript_segments.py -q
        if ($LASTEXITCODE) { throw 'API checks failed.' }
        return
    }
    if ($Action -eq 'start') {
        if (-not (Test-Path 'artifacts/local-dev/api.env')) { throw 'Private local API configuration is missing.' }
        & docker compose --env-file deploy/ui-preview.defaults -f compose.ui-dev.yaml up -d --build --wait --wait-timeout 180
        if ($LASTEXITCODE) { throw 'Docker preview startup failed.' }
        Write-Host 'Full Docker portal: http://127.0.0.1:5175/'
    } elseif ($Action -eq 'stop') {
        & docker compose --env-file deploy/ui-preview.defaults -f compose.ui-dev.yaml down
    } elseif ($Action -eq 'logs') {
        & docker compose --env-file deploy/ui-preview.defaults -f compose.ui-dev.yaml logs --tail 100
    } else {
        & docker compose --env-file deploy/ui-preview.defaults -f compose.ui-dev.yaml ps
    }
    if ($LASTEXITCODE) { throw "Docker preview action failed: $Action" }
} finally { Pop-Location }
