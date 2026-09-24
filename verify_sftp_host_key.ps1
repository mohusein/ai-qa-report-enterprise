#Requires -RunAsAdministrator

$ErrorActionPreference = "Stop"
$outputPath = Join-Path $PSScriptRoot ".sftp-server-fingerprint"

& ssh-keygen.exe -lf "C:\ProgramData\ssh\ssh_host_ed25519_key.pub" -E sha256 |
    Set-Content -LiteralPath $outputPath -Encoding ascii
