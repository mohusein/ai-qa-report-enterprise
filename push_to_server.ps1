# push_to_server.ps1
# Run this from your Windows machine to copy the project to the Linux server
# Usage: Right-click -> Run with PowerShell, or run in terminal

$SERVER = "itadmin@192.168.10.185"
$REMOTE = "/home/itadmin/qa-report-git"
$LOCAL  = $PSScriptRoot
$ErrorActionPreference = "Stop"
$PSNativeCommandUseErrorActionPreference = $true

Write-Host "=== Pushing project to $SERVER ===" -ForegroundColor Cyan

# Create remote folder
ssh $SERVER "mkdir -p $REMOTE"

# Copy all project files (excludes the db file and key files for safety)
# Include every root Python module so API dependencies are transferred together.
$files = @((Get-ChildItem -LiteralPath $LOCAL -Filter "*.py" -File).Name) + @(
    "requirements.txt", "Dockerfile", ".dockerignore", "compose.yaml",
    "docker-compose.yml", "compose.qa-report-internal.yaml", "compose.blue-only.yaml"
)
# Keep the server's active Compose configuration and environment intact.
ssh $SERVER "mkdir -p $REMOTE/deploy/incoming"


foreach ($file in $files) {
    $src = Join-Path $LOCAL $file
    if (Test-Path $src) {
        Write-Host "  Copying $file..." -ForegroundColor Gray
        if ($file -like "*compose*" -or $file -in @("Dockerfile", ".dockerignore")) {
            scp $src "${SERVER}:${REMOTE}/deploy/incoming/${file}"
        } else {
            scp $src "${SERVER}:${REMOTE}/${file}"
        }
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
Write-Host "Files transferred. Docker configuration candidates are in deploy/incoming." -ForegroundColor Yellow
Write-Host "  ssh $SERVER" -ForegroundColor White
Write-Host "  cd /home/itadmin/qa-report-git" -ForegroundColor White
Write-Host ""
Write-Host "Server credentials remain in the existing private environment file." -ForegroundColor Yellow
