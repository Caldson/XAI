#requires -Version 5.1
<#
.SYNOPSIS
  Stop the local xring-ai1.0:0.8b cloud bridge processes.

.DESCRIPTION
  Stops llama-server, tunnelmole, and cloudflared started for the cloud bridge.
  The Worker keeps its upstream secret; once the upstream is unreachable it
  falls back to Workers AI automatically. It does not delete any Cloudflare
  resources, secrets, or tunnel DNS records.
#>
[CmdletBinding()]
param()

$ErrorActionPreference = "SilentlyContinue"

function Stop-Matching([string]$Pattern, [string]$Label) {
    $targets = Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -and $_.CommandLine -match $Pattern }
    if (-not $targets) {
        Write-Host "  ${Label}: not running"
        return
    }
    foreach ($item in $targets) {
        Stop-Process -Id $item.ProcessId -Force -ErrorAction SilentlyContinue
        Write-Host "  ${Label}: stopped pid $($item.ProcessId)"
    }
}

Write-Host ""
Write-Host "Stopping XAI cloud bridge processes..." -ForegroundColor Cyan
Stop-Matching "llama-server\.exe" "llama-server"
Stop-Matching "tunnelmole" "tunnelmole"
Stop-Matching "cloudflared\.exe.*tunnel" "cloudflared tunnel"
Write-Host "Done. The Worker will fall back to Workers AI until the bridge is started again." -ForegroundColor Green
