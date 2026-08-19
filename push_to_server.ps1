# push_to_server.ps1
# Run this from your Windows machine to copy the project to the Linux server
# Usage: Right-click -> Run with PowerShell, or run in terminal

$SERVER = "jason@192.168.11.68"
$REMOTE = "~/qa-report"
$LOCAL  = $PSScriptRoot

Write-Host "=== Pushing project to $SERVER ===" -ForegroundColor Cyan

# Create remote folder
ssh $SERVER "mkdir -p $REMOTE"

# Copy all project files (excludes the db file and key files for safety)
$files = @(
    "app.py",
    "config.py",
    "criteria.py",
    "dashboard.py",
    "db.py",
    "engine.py",
    "file_parser.py",
    "rubric.py",
    "security.py",
    "sftp_sync.py",
    "ingestion_worker.py",
    "maintenance.py",
    "update_company_categories.py",
    "rescore_equal_weights.py",
    "regrade_reports.py",
    "http_archive_sync.py",
    "vicidial_db_sync.py",
    "requirements.txt",
    "deploy.sh",
    "start_ingestion_worker.sh",
    "configure_openai.py"
)

foreach ($file in $files) {
    $src = Join-Path $LOCAL $file
    if (Test-Path $src) {
        Write-Host "  Copying $file..." -ForegroundColor Gray
        scp $src "${SERVER}:${REMOTE}/${file}"
    }
}

# Copy package directories needed by ingestion and the portal API
foreach ($folder in @("ingestion", "api")) {
    $src = Join-Path $LOCAL $folder
    if (Test-Path $src) {
        Write-Host "  Copying $folder/..." -ForegroundColor Gray
        scp -r $src "${SERVER}:${REMOTE}/"
    }
}

# Publish the compiled React portal served by FastAPI.
$frontendDist = Join-Path $LOCAL "frontend\dist"
if (Test-Path $frontendDist) {
    Write-Host "  Copying frontend production bundle..." -ForegroundColor Gray
    ssh $SERVER "mkdir -p $REMOTE/frontend"
    scp -r $frontendDist "${SERVER}:${REMOTE}/frontend/"
} else {
    Write-Warning "frontend/dist was not found. Run 'npm run build' in frontend first."
}

# Copy .streamlit config folder
Write-Host "  Copying .streamlit/config.toml..." -ForegroundColor Gray
ssh $SERVER "mkdir -p $REMOTE/.streamlit"
scp "$LOCAL\.streamlit\config.toml" "${SERVER}:${REMOTE}/.streamlit/config.toml"

Write-Host ""
Write-Host "=== Files copied! ===" -ForegroundColor Green
Write-Host ""
Write-Host "Now SSH in and run the deploy script:" -ForegroundColor Yellow
Write-Host "  ssh $SERVER" -ForegroundColor White
Write-Host "  cd qa-report && bash deploy.sh" -ForegroundColor White
Write-Host ""
Write-Host "Then copy your Deepgram key and protected environment file:" -ForegroundColor Yellow
Write-Host "  scp deepgram_key.txt ${SERVER}:${REMOTE}/deepgram_key.txt" -ForegroundColor White
Write-Host "  scp .env ${SERVER}:${REMOTE}/.env" -ForegroundColor White
