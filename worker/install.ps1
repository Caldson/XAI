# XAI Desktop one-click installer for Windows.
# Usage:
#   irm https://xai.caldson.us.ci/install.ps1 | iex
#
# What it does:
#   1. Installs Ollama (winget, or the official installer) if missing.
#   2. Installs Python 3.12 (winget) if missing.
#   3. Downloads the XAI Desktop source from GitHub.
#   4. Pulls the xring-ai1.0:0.8b model from Ollama and tags it locally.
#   5. Creates an "XAI Desktop" launcher + desktop / Start Menu shortcuts.
#
# Optional flags when running the script directly:
#   -InstallDir "C:\Users\me\XAI"   -NoLaunch   -DryRun

[CmdletBinding()]
param(
    [string]$InstallDir = (Join-Path $env:LOCALAPPDATA "XAI"),
    [string]$Model = "xring-ai1.0:0.8b",
    [string]$OllamaRemoteModel = "minecraftcaldson/xring-ai1.0:0.8b",
    [switch]$NoLaunch,
    [switch]$DryRun
)

$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"
try { [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12 } catch {}

$RepoZip = "https://github.com/Caldson/XAI/archive/refs/heads/main.zip"

function Write-Step([string]$Message) {
    Write-Host ""
    Write-Host "==> $Message" -ForegroundColor Cyan
}

function Write-Ok([string]$Message) {
    Write-Host "    OK: $Message" -ForegroundColor Green
}

function Update-PathFromRegistry {
    $machine = [Environment]::GetEnvironmentVariable("Path", "Machine")
    $user = [Environment]::GetEnvironmentVariable("Path", "User")
    $env:Path = (($machine, $user) | Where-Object { $_ }) -join ";"
}

function Resolve-Python {
    $candidates = @()
    foreach ($name in @("python", "python3")) {
        $cmd = Get-Command $name -ErrorAction SilentlyContinue
        if ($cmd -and $cmd.Source) { $candidates += $cmd.Source }
    }
    if (Test-Path "$env:LOCALAPPDATA\Programs\Python") {
        $candidates += Get-ChildItem "$env:LOCALAPPDATA\Programs\Python" -Filter "python.exe" -Recurse -ErrorAction SilentlyContinue | ForEach-Object { $_.FullName }
    }
    $candidates += @("C:\Python312\python.exe", "C:\Python311\python.exe", "C:\Python310\python.exe")
    foreach ($candidate in ($candidates | Select-Object -Unique)) {
        if (-not $candidate -or -not (Test-Path $candidate)) { continue }
        try {
            $version = (& $candidate --version 2>&1 | Out-String)
            if ($version -match "Python 3\.(\d+)") {
                if ([int]$Matches[1] -ge 10) { return $candidate }
            }
        } catch {}
    }
    $py = Get-Command "py" -ErrorAction SilentlyContinue
    if ($py) {
        try {
            $resolved = (& py -3 -c "import sys; print(sys.executable)" 2>$null | Select-Object -First 1)
            if ($resolved -and (Test-Path $resolved.Trim())) { return $resolved.Trim() }
        } catch {}
    }
    return $null
}

function Ensure-Python {
    $python = Resolve-Python
    if ($python) { Write-Ok "Python: $python"; return $python }
    if ($DryRun) {
        Write-Host "    [dry-run] would install Python 3.12 via winget"
        return $null
    }
    $winget = Get-Command "winget" -ErrorAction SilentlyContinue
    if (-not $winget) {
        throw "Python 3.10+ is required. Install Python 3.12 from https://www.python.org/downloads/ and run this installer again."
    }
    Write-Step "Installing Python 3.12 via winget..."
    & winget install --id Python.Python.3.12 -e --silent --accept-package-agreements --accept-source-agreements | Out-Host
    Update-PathFromRegistry
    $python = Resolve-Python
    if (-not $python) { throw "Python was installed but python.exe could not be found. Restart PowerShell and try again." }
    Write-Ok "Python: $python"
    return $python
}

function Ensure-Ollama {
    $cmd = Get-Command "ollama" -ErrorAction SilentlyContinue
    if ($cmd -and $cmd.Source) { Write-Ok "Ollama: $($cmd.Source)"; return $cmd.Source }
    if ($DryRun) {
        Write-Host "    [dry-run] would install Ollama via winget (or https://ollama.com/download/OllamaSetup.exe)"
        return $null
    }
    $winget = Get-Command "winget" -ErrorAction SilentlyContinue
    if ($winget) {
        Write-Step "Installing Ollama via winget..."
        & winget install --id Ollama.Ollama -e --silent --accept-package-agreements --accept-source-agreements | Out-Host
    } else {
        Write-Step "Downloading the Ollama installer..."
        $setup = Join-Path $env:TEMP "OllamaSetup.exe"
        Invoke-WebRequest -Uri "https://ollama.com/download/OllamaSetup.exe" -OutFile $setup -UseBasicParsing
        Write-Step "Running the Ollama installer silently..."
        Start-Process -FilePath $setup -ArgumentList "/silent" -Wait
    }
    Update-PathFromRegistry
    $cmd = Get-Command "ollama" -ErrorAction SilentlyContinue
    if ($cmd -and $cmd.Source) { Write-Ok "Ollama: $($cmd.Source)"; return $cmd.Source }
    $fallback = Join-Path $env:LOCALAPPDATA "Programs\Ollama\ollama.exe"
    if (Test-Path $fallback) { Write-Ok "Ollama: $fallback"; return $fallback }
    throw "Ollama was installed but ollama.exe could not be found. Restart PowerShell and try again."
}

function Ensure-OllamaRunning([string]$Ollama) {
    if ($DryRun) {
        Write-Host "    [dry-run] would start 'ollama serve' if needed"
        return
    }
    try {
        Invoke-RestMethod -Uri "http://127.0.0.1:11434/api/tags" -TimeoutSec 2 | Out-Null
        Write-Ok "Ollama service is already running"
        return
    } catch {}
    Write-Step "Starting the Ollama service..."
    Start-Process -FilePath $Ollama -ArgumentList "serve" -WindowStyle Hidden
    for ($i = 0; $i -lt 40; $i++) {
        Start-Sleep -Milliseconds 500
        try {
            Invoke-RestMethod -Uri "http://127.0.0.1:11434/api/tags" -TimeoutSec 2 | Out-Null
            Write-Ok "Ollama service started"
            return
        } catch {}
    }
    throw "Ollama service did not start on http://127.0.0.1:11434"
}

function Install-AppSource {
    if ($DryRun) {
        Write-Host "    [dry-run] would download $RepoZip and extract into $InstallDir"
        return
    }
    Write-Step "Downloading XAI Desktop from GitHub..."
    $stamp = [guid]::NewGuid().ToString("N")
    $zip = Join-Path $env:TEMP "XAI-main-$stamp.zip"
    $tmp = Join-Path $env:TEMP "XAI-extract-$stamp"
    Invoke-WebRequest -Uri $RepoZip -OutFile $zip -UseBasicParsing
    Expand-Archive -Path $zip -DestinationPath $tmp -Force
    $root = Get-ChildItem $tmp -Directory | Select-Object -First 1
    if (-not $root) { throw "Unexpected archive layout" }
    New-Item -ItemType Directory -Path $InstallDir -Force | Out-Null
    Copy-Item -Path (Join-Path $root.FullName "*") -Destination $InstallDir -Recurse -Force
    New-Item -ItemType Directory -Path (Join-Path $InstallDir "workspace") -Force | Out-Null
    Remove-Item $tmp, $zip -Recurse -Force -ErrorAction SilentlyContinue
    Write-Ok "XAI Desktop installed at $InstallDir"
}

function Install-Model([string]$Ollama) {
    if ($DryRun) {
        Write-Host "    [dry-run] would run: ollama pull $OllamaRemoteModel; ollama cp $OllamaRemoteModel $Model"
        return
    }
    Write-Step "Pulling the model: $OllamaRemoteModel"
    & $Ollama pull $OllamaRemoteModel
    if ($LASTEXITCODE -ne 0) { throw "ollama pull failed with exit code $LASTEXITCODE" }
    Write-Step "Tagging the local model as $Model"
    & $Ollama cp $OllamaRemoteModel $Model
    if ($LASTEXITCODE -ne 0) { throw "ollama cp failed with exit code $LASTEXITCODE" }
    Write-Ok "Model ready: $Model"
}

function Create-Launcher([string]$Python) {
    $launcher = Join-Path $InstallDir "XAI Desktop.cmd"
    if ($DryRun) {
        Write-Host "    [dry-run] would create $launcher"
        return $launcher
    }
    $content = @"
@echo off
setlocal
cd /d "%~dp0"
start "" /min "$Python" "server\app.py"
timeout /t 3 /nobreak >nul
start "" "http://127.0.0.1:4350/?provider=ollama"
endlocal
"@
    Set-Content -Path $launcher -Value $content -Encoding ASCII
    return $launcher
}

function New-Shortcut([string]$ShortcutPath, [string]$Target, [string]$WorkDir, [string]$Description) {
    try {
        $shell = New-Object -ComObject WScript.Shell
        $shortcut = $shell.CreateShortcut($ShortcutPath)
        $shortcut.TargetPath = $Target
        $shortcut.WorkingDirectory = $WorkDir
        $shortcut.Description = $Description
        $shortcut.IconLocation = "$env:SystemRoot\System32\shell32.dll,13"
        $shortcut.Save()
    } catch {
        Write-Host "    Warning: could not create shortcut $ShortcutPath ($($_.Exception.Message))" -ForegroundColor Yellow
    }
}

Write-Host ""
Write-Host "==============================================" -ForegroundColor DarkCyan
Write-Host "  XAI Desktop installer  -  xring-ai1.0:0.8b" -ForegroundColor Cyan
Write-Host "==============================================" -ForegroundColor DarkCyan
if ($DryRun) { Write-Host "DRY RUN: no changes will be made." -ForegroundColor Yellow }
Write-Host "Install directory: $InstallDir"

$python = Ensure-Python
$ollama = Ensure-Ollama
Install-AppSource
if (-not $DryRun) {
    Ensure-OllamaRunning $ollama
    Install-Model $ollama
    $launcher = Create-Launcher $python
    $desktop = [Environment]::GetFolderPath("Desktop")
    $startMenu = [Environment]::GetFolderPath("Programs")
    if ($desktop) { New-Shortcut (Join-Path $desktop "XAI Desktop.lnk") $launcher $InstallDir "XAI Desktop (xring-ai1.0:0.8b)" }
    if ($startMenu) {
        New-Item -ItemType Directory -Path (Join-Path $startMenu "XAI Desktop") -Force | Out-Null
        New-Shortcut (Join-Path $startMenu "XAI Desktop\XAI Desktop.lnk") $launcher $InstallDir "XAI Desktop (xring-ai1.0:0.8b)"
    }
    Write-Step "Finished"
    Write-Host "  Start:  $launcher" -ForegroundColor Green
    Write-Host "  UI:     http://127.0.0.1:4350/?provider=ollama" -ForegroundColor Green
    Write-Host "  Model:  $Model (Ollama)" -ForegroundColor Green
    if (-not $NoLaunch) {
        Start-Process -FilePath "cmd.exe" -ArgumentList "/c", "`"$launcher`"" -WindowStyle Hidden
        Write-Host "  XAI Desktop is starting..." -ForegroundColor Green
    }
} else {
    Write-Host ""
    Write-Host "Dry run complete." -ForegroundColor Yellow
}
