#Requires -RunAsAdministrator

$ErrorActionPreference = "Stop"
$logPath = Join-Path $PSScriptRoot ".sftp-provision-result"
$account = "qa-ingestion"
$profilePath = "C:\Users\$account"
$sshPath = Join-Path $profilePath ".ssh"
$authorizedKeysPath = Join-Path $sshPath "authorized_keys"
$archivePath = Join-Path $profilePath "archive"
$publicKeyPath = Join-Path $PSScriptRoot ".ssh\qa_sftp_key_unattended.pub"
$systemAuthorizedKeysPath = "C:\ProgramData\ssh\qa_ingestion_authorized_keys"
$sshdConfigPath = "C:\ProgramData\ssh\sshd_config"
$sshdConfigBackupPath = "C:\ProgramData\ssh\sshd_config.qa-ingestion-backup"
$policyMarker = "# qa-ingestion SFTP-only policy"

try {
    if (-not (Get-LocalUser -Name $account -ErrorAction SilentlyContinue)) {
        throw "Local account '$account' does not exist."
    }
    if (-not (Test-Path -LiteralPath $publicKeyPath -PathType Leaf)) {
        throw "Public key not found: $publicKeyPath"
    }

    if (Test-Path -LiteralPath $profilePath) {
        & takeown.exe /F $profilePath /R /D Y | Out-Null
        & icacls.exe $profilePath /grant:r "Administrators:(OI)(CI)F" "SYSTEM:(OI)(CI)F" "${account}:(OI)(CI)F" /T | Out-Null
    }

    New-Item -ItemType Directory -Path $sshPath -Force | Out-Null
    New-Item -ItemType Directory -Path $archivePath -Force | Out-Null
    Get-Content -LiteralPath $publicKeyPath |
        Set-Content -LiteralPath $authorizedKeysPath -Encoding ascii
    Get-Content -LiteralPath $publicKeyPath |
        Set-Content -LiteralPath $systemAuthorizedKeysPath -Encoding ascii

    & icacls.exe $profilePath /inheritance:r /grant:r "${account}:(OI)(CI)F" "SYSTEM:(OI)(CI)F" "Administrators:(OI)(CI)F" | Out-Null
    & icacls.exe $sshPath /inheritance:r /grant:r "${account}:(OI)(CI)F" "SYSTEM:(OI)(CI)F" "Administrators:(OI)(CI)F" | Out-Null
    & icacls.exe $authorizedKeysPath /inheritance:r /grant:r "${account}:F" "SYSTEM:F" "Administrators:F" | Out-Null
    & icacls.exe $systemAuthorizedKeysPath /inheritance:r /grant:r "SYSTEM:F" "Administrators:F" | Out-Null

    $sshdConfig = Get-Content -LiteralPath $sshdConfigPath -Raw
    if (-not $sshdConfig.Contains($policyMarker)) {
        Copy-Item -LiteralPath $sshdConfigPath -Destination $sshdConfigBackupPath -Force
        @"

$policyMarker
Match User $account
    AuthorizedKeysFile __PROGRAMDATA__/ssh/qa_ingestion_authorized_keys
    ForceCommand internal-sftp
    AllowTcpForwarding no
    PermitTunnel no
    X11Forwarding no
"@ | Add-Content -LiteralPath $sshdConfigPath -Encoding ascii
    }

    & "C:\Windows\System32\OpenSSH\sshd.exe" -t -f $sshdConfigPath
    if ($LASTEXITCODE -ne 0) {
        Copy-Item -LiteralPath $sshdConfigBackupPath -Destination $sshdConfigPath -Force
        throw "sshd_config validation failed; the previous configuration was restored."
    }
    Restart-Service sshd
    "Provisioned $account for public-key SFTP access." |
        Set-Content -LiteralPath $logPath -Encoding ascii
}
catch {
    ($_ | Out-String) | Set-Content -LiteralPath $logPath -Encoding utf8
    throw
}
