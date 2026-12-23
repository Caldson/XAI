#requires -Version 5.1
<#
.SYNOPSIS
  Start the real xring-ai1.0:0.8b cloud bridge and point xai.caldson.us.ci/v1 at it.

.DESCRIPTION
  The Cloudflare Worker proxies /v1/* to an OpenAI-compatible llama.cpp server
  running on this PC. This script starts llama-server (Q8_0 GGUF), opens a public
  tunnel (Cloudflare named tunnel if its DNS CNAME exists, otherwise tunnelmole),
  stores the upstream URL/API key as Worker secrets, and deploys the Worker.

  Requires: .venv (for nothing here), worker/node_modules (wrangler), Node/npx,
  .tools/llama/llama-server.exe (or run .tools/start-llama.ps1 once), and a
  wrangler login for the XAI Cloudflare account.

  The PC must stay on while the cloud endpoint uses the real model. When the
  upstream is unreachable the Worker falls back to Workers AI automatically.

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File cloud-model\start.ps1
  powershell -ExecutionPolicy Bypass -File cloud-model\start.ps1 -Tunnel tunnelmole
  powershell -ExecutionPolicy Bypass -File cloud-model\start.ps1 -SkipWorkerUpdate
#>
[CmdletBinding()]
param(
    [ValidateSet("auto", "named", "tunnelmole")]
    [string]$Tunnel = "auto",
    [switch]$SkipWorkerUpdate,
    [switch]$NoDeploy
)

$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"

$Root = Split-Path -Parent $PSScriptRoot
$Tools = Join-Path $Root ".tools"
$Llama = Join-Path $Tools "llama\llama-server.exe"
$Gguf = Join-Path $Root "models\xring-ai-0.8b-q8_0.gguf"
$KeyFile = Join-Path $Tools "llama-api-key.txt"
$UrlFile = Join-Path $Tools "tunnelmole-url.txt"
$Wrangler = Join-Path $Root "worker\node_modules\.bin\wrangler.cmd"
$StableHost = "https://xring.caldson.us.ci"
$PublicBase = "https://xai.caldson.us.ci"
$NamedTokenFile = Join-Path $Tools "tunnel-token.txt"

function Write-Step([string]$Message) { Write-Host ""; Write-Host "==> $Message" -ForegroundColor Cyan }
function Write-Ok([string]$Message) { Write-Host "    OK: $Message" -ForegroundColor Green }

function Test-Url([string]$Url) {
    try {
        $response = Invoke-WebRequest -Uri $Url -UseBasicParsing -TimeoutSec 5
        return ($response.StatusCode -ge 200 -and $response.StatusCode -lt 500)
    } catch {
        return $false
    }
}

function Resolve-Host([string]$HostName) {
    try {
        return [bool](Resolve-DnsName -Name $HostName -Type A -ErrorAction Stop | Select-Object -First 1)
    } catch {
        return $false
    }
}

function Get-OrCreate-Key {
    New-Item -ItemType Directory -Path $Tools -Force | Out-Null
    if (Test-Path $KeyFile) {
        $value = ([IO.File]::ReadAllText($KeyFile)).Trim()
        if ($value.Length -ge 16) { return $value }
    }
    $bytes = New-Object byte[] 32
    $rng = [System.Security.Cryptography.RandomNumberGenerator]::Create()
    $rng.GetBytes($bytes)
    $rng.Dispose()
    $value = -join ($bytes | ForEach-Object { $_.ToString("x2") })
    [IO.File]::WriteAllText($KeyFile, $value, (New-Object System.Text.UTF8Encoding($false)))
    return $value
}

function Start-LlamaServer([string]$Key) {
    if (Test-Url "http://127.0.0.1:8080/health") {
        Write-Ok "llama-server already running on 127.0.0.1:8080"
        return
    }
    if (-not (Test-Path $Llama)) {
        throw "llama-server.exe not found at $Llama. Download the llama.cpp Windows CPU release into .tools\llama (see docs/cloud-model-plan.md), then retry."
    }
    if (-not (Test-Path $Gguf)) {
        throw "GGUF not found at $Gguf. Convert/download it first (see OLLAMA.md)."
    }
    Write-Step "Starting llama-server with the Q8_0 GGUF..."
    $args = @(
        "-m", $Gguf,
        "--alias", "xring-ai1.0:0.8b",
        "--host", "127.0.0.1",
        "--port", "8080",
        "--ctx-size", "4096",
        "--threads", "4",
        "--threads-batch", "4",
        "--parallel", "1",
        "--jinja",
        "--reasoning", "off",
        "--reasoning-budget", "0",
        "--api-key", $Key
    )
    $log = Join-Path $Tools "llama-server.log"
    $err = Join-Path $Tools "llama-server.err.log"
    Start-Process -FilePath $Llama -ArgumentList $args -RedirectStandardOutput $log -RedirectStandardError $err -WindowStyle Hidden | Out-Null
    for ($i = 0; $i -lt 60; $i++) {
        Start-Sleep -Milliseconds 1000
        if (Test-Url "http://127.0.0.1:8080/health") { Write-Ok "llama-server is ready"; return }
    }
    throw "llama-server did not become ready; see $err"
}

function Start-Tunnelmole {
    if (Test-Path $UrlFile) {
        $existing = ([IO.File]::ReadAllText($UrlFile)).Trim()
        if ($existing -match "^https://[a-z0-9.-]+\.tunnelmole\.net$" -and (Test-Url "$existing/health")) {
            Write-Ok "tunnelmole already forwarding: $existing"
            return $existing
        }
    }
    $npx = Get-Command "npx.cmd" -ErrorAction SilentlyContinue
    if (-not $npx) { throw "npx not found; install Node.js or use -Tunnel named after adding the DNS CNAME." }
    Write-Step "Starting tunnelmole (temporary public URL)..."
    $out = Join-Path $Tools "tunnelmole.out.log"
    $err = Join-Path $Tools "tunnelmole.err.log"
    Remove-Item $out, $err -Force -ErrorAction SilentlyContinue
    Start-Process -FilePath "npx.cmd" -ArgumentList @("-y", "tunnelmole", "8080") -RedirectStandardOutput $out -RedirectStandardError $err -WindowStyle Hidden | Out-Null
    for ($i = 0; $i -lt 60; $i++) {
        Start-Sleep -Milliseconds 1000
        $text = Get-Content $out -Raw -ErrorAction SilentlyContinue
        if ($text -match "https://[a-z0-9.-]+\.tunnelmole\.net") {
            $url = $Matches[0].TrimEnd(".")
            [IO.File]::WriteAllText($UrlFile, $url, (New-Object System.Text.UTF8Encoding($false)))
            Write-Ok "tunnelmole URL: $url"
            return $url
        }
    }
    throw "tunnelmole did not print a public URL; see $err"
}

function Start-NamedTunnel {
    if (-not (Resolve-Host "xring.caldson.us.ci")) {
        throw "xring.caldson.us.ci does not resolve. Add the DNS CNAME first (see docs/cloud-model-plan.md), or use -Tunnel tunnelmole."
    }
    if (-not (Test-Path (Join-Path $Tools "cloudflared.exe"))) {
        throw "cloudflared.exe not found in .tools; see docs/cloud-model-plan.md."
    }
    if (Test-Url "$StableHost/health") {
        Write-Ok "named tunnel already serving $StableHost"
        return $StableHost
    }
    if (-not (Test-Path $NamedTokenFile)) { throw "tunnel token missing: $NamedTokenFile" }
    Write-Step "Starting Cloudflare named tunnel..."
    $env:TUNNEL_TOKEN = ([IO.File]::ReadAllText($NamedTokenFile)).Trim()
    $out = Join-Path $Tools "cloudflared.out.log"
    $err = Join-Path $Tools "cloudflared.err.log"
    Start-Process -FilePath (Join-Path $Tools "cloudflared.exe") -ArgumentList @("tunnel", "--edge", "198.41.192.67:7844", "--edge", "198.41.200.233:7844", "--no-prechecks", "--protocol", "http2", "run") -RedirectStandardOutput $out -RedirectStandardError $err -WindowStyle Hidden | Out-Null
    for ($i = 0; $i -lt 60; $i++) {
        Start-Sleep -Milliseconds 1000
        if (Test-Url "$StableHost/health") { Write-Ok "named tunnel is serving $StableHost"; return $StableHost }
    }
    throw "named tunnel did not become reachable; check $err"
}

function Update-Worker([string]$BaseUrl, [string]$Key) {
    if (-not (Test-Path $Wrangler)) { throw "wrangler not found at $Wrangler (run npm install in worker/)." }
    $secretsFile = Join-Path $Tools "worker-secrets.json"
    $json = @{ UPSTREAM_API_KEY = $Key; UPSTREAM_BASE_URL = $BaseUrl } | ConvertTo-Json -Compress
    [IO.File]::WriteAllText($secretsFile, $json, (New-Object System.Text.UTF8Encoding($false)))
    Write-Step "Updating Worker secrets and deploying..."
    Push-Location (Join-Path $Root "worker")
    try {
        & $Wrangler secret bulk $secretsFile 2>&1 | Select-Object -Last 2 | Out-Host
        if (-not $NoDeploy) {
            & $Wrangler deploy 2>&1 | Select-Object -Last 3 | Out-Host
        }
    } finally {
        Pop-Location
    }
    Remove-Item $secretsFile -Force -ErrorAction SilentlyContinue
    Start-Sleep -Seconds 2
    $health = Invoke-RestMethod -Uri "$PublicBase/health" -TimeoutSec 15
    if ($health.backend -ne "upstream") {
        throw "Worker health reports backend=$($health.backend); the upstream was not picked up. Check the secret/deploy output."
    }
    Write-Ok "Worker backend is upstream; cloud endpoint now uses the real model"
}

Write-Host ""
Write-Host "==============================================" -ForegroundColor DarkCyan
Write-Host "  XAI cloud bridge - xring-ai1.0:0.8b" -ForegroundColor Cyan
Write-Host "==============================================" -ForegroundColor DarkCyan

$key = Get-OrCreate-Key
Start-LlamaServer $key

if ($Tunnel -eq "auto") {
    $Tunnel = if ((Test-Path $NamedTokenFile) -and (Resolve-Host "xring.caldson.us.ci")) { "named" } else { "tunnelmole" }
}
if ($Tunnel -eq "named") {
    $public = Start-NamedTunnel
} else {
    $public = Start-Tunnelmole
}

$upstream = $public.TrimEnd("/") + "/v1"
Write-Host ""
Write-Host "  Upstream: $upstream"
Write-Host "  Cloud:    $PublicBase/v1"
Write-Host "  Note:     this PC must stay on; otherwise the Worker falls back to Workers AI."

if (-not $SkipWorkerUpdate) {
    Update-Worker $upstream $key
} else {
    Write-Host "  Skipped Worker update (-SkipWorkerUpdate)."
}
