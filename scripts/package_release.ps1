param(
    [Parameter(Mandatory = $true)]
    [string]$OutputArchive
)

$projectRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$archivePath = [System.IO.Path]::GetFullPath($OutputArchive)
$temporaryRoot = Join-Path ([System.IO.Path]::GetTempPath()) ("qa-report-package-" + [guid]::NewGuid())
$staging = Join-Path $temporaryRoot "qa-report"

try {
    New-Item -ItemType Directory -Path $staging | Out-Null
    $excludedDirectories = @(
        ".git", ".ssh", ".venv", "venv", "node_modules", "dist", "build",
        "logs", "recordings", "transcripts", "backups", "ingested_audio",
        "output", "__pycache__", ".pytest_cache"
    )
    $excludedPatterns = @(
        ".env", ".env.*", "*.env", "*.log", "*.db", "*.db-*", "*.sqlite*",
        "*.dump", "*.pem", "*.key", "*.pyc", "*.tar", "*.tar.gz"
    )
    Get-ChildItem -LiteralPath $projectRoot -Recurse -Force -File | ForEach-Object {
        $sourceFile = $_
        $relative = $_.FullName.Substring($projectRoot.Length).TrimStart('\')
        $parts = $relative -split '[\\/]'
        if ($parts | Where-Object { $_ -in $excludedDirectories }) { return }
        if ($excludedPatterns | Where-Object { $sourceFile.Name -like $_ }) { return }
        $target = Join-Path $staging $relative
        New-Item -ItemType Directory -Path (Split-Path $target) -Force | Out-Null
        Copy-Item -LiteralPath $_.FullName -Destination $target
    }
    Compress-Archive -LiteralPath $staging -DestinationPath $archivePath -Force
    Write-Output "Created sanitized package: $archivePath"
}
finally {
    if (Test-Path -LiteralPath $temporaryRoot) {
        Remove-Item -LiteralPath $temporaryRoot -Recurse -Force
    }
}
