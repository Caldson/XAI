# Run test_prompts.json against a local GGUF with the bundled llama.cpp binaries.
# Text prompts use llama-cli; the vision prompt uses llama-mtmd-cli + mmproj.
# NOTE: keep this file ASCII-only. Windows PowerShell 5.1 mis-parses UTF-8 .ps1
# without BOM; the Chinese system prompt lives in system_prompt.txt (read as UTF-8).
# Example:
#   powershell -NoProfile -ExecutionPolicy Bypass -File .\model\xring2\run_tests.ps1 `
#       -Gguf .\models\xring2\xring-ai2.0-0.8b-q8_0.gguf
#   powershell -NoProfile -ExecutionPolicy Bypass -File .\model\xring2\run_tests.ps1 `
#       -Gguf .\models\xring2\xring-ai2.0-0.8b-q8_0.gguf -Only vision
param(
    [Parameter(Mandatory = $true)][string]$Gguf,
    [string]$Mmproj = ".\models\xring2\mmproj-qwen3.5-0.8b.gguf",
    [string]$Only = "",
    [int]$MaxTokens = 160,
    [int]$Threads = 8,
    [string]$SystemPrompt = ""
)
$ErrorActionPreference = "Continue"  # native stderr (llama.cpp logs) must not abort the loop
$Root = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
$Gguf = (Resolve-Path $Gguf).Path
$Cli = Join-Path $Root ".tools\llama\llama-cli.exe"
$Mtmd = Join-Path $Root ".tools\llama\llama-mtmd-cli.exe"
$Prompts = Get-Content (Join-Path $PSScriptRoot "test_prompts.json") -Raw -Encoding UTF8 | ConvertFrom-Json
if (-not $SystemPrompt) {
    $spFile = Join-Path $PSScriptRoot "system_prompt.txt"
    if (Test-Path $spFile) { $SystemPrompt = (Get-Content $spFile -Raw -Encoding UTF8).Trim() }
}
$OutDir = Join-Path $Root "models\xring2\test-outputs"
New-Item -ItemType Directory -Force -Path $OutDir | Out-Null
foreach ($item in $Prompts) {
    if ($Only -and ($item.id -notlike "*$Only*")) { continue }
    $outFile = Join-Path $OutDir ("{0}.txt" -f $item.id)
    Write-Host "=== $($item.id) [$($item.lang)] ===" -ForegroundColor Cyan
    if (($item.PSObject.Properties.Name -contains "image") -and $item.image) {
        $img = Join-Path $Root $item.image
        & $Mtmd -m $Gguf --mmproj (Join-Path $Root $Mmproj) -sys $SystemPrompt --image $img -p $item.prompt -n $MaxTokens -t $Threads --no-warmup 2>&1 |
            Where-Object { $_ -notmatch "^\d+\.\d+\.\d+\.\d+ [IWE] " } | Tee-Object -FilePath $outFile
    }
    else {
        & $Cli -m $Gguf -sys $SystemPrompt -p $item.prompt -n $MaxTokens -t $Threads --temp 0.6 --top-p 0.9 `
            --reasoning off --reasoning-budget 0 --no-warmup 2>&1 |
            Where-Object { $_ -notmatch "^\d+\.\d+\.\d+\.\d+ [IWE] " } | Tee-Object -FilePath $outFile
    }
    Write-Host ""
}
