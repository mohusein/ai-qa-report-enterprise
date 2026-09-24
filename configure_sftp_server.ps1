#Requires -RunAsAdministrator

$ErrorActionPreference = "Stop"
$ruleName = "Allow SFTP from QA workstation"
$clientAddress = "192.168.11.118"

Set-Service -Name sshd -StartupType Automatic
Start-Service -Name sshd

Remove-NetFirewallRule -DisplayName $ruleName -ErrorAction SilentlyContinue
New-NetFirewallRule `
    -DisplayName $ruleName `
    -Direction Inbound `
    -Action Allow `
    -Protocol TCP `
    -LocalPort 22 `
    -RemoteAddress $clientAddress `
    -Profile Private | Out-Null

Get-Service sshd | Select-Object Name, Status, StartType
Get-NetFirewallRule -DisplayName $ruleName |
    Select-Object DisplayName, Enabled, Profile, Direction, Action

Write-Host "OpenSSH/SFTP configuration completed successfully."
