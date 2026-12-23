# Convert a merged HF model directory to a quantized GGUF using the local llama.cpp checkout.
# Example:
#   .\model\xring2\export_gguf.ps1 -ModelDir .\models\xring2\xring-ai2.0-0.8b `
#       -OutFile .\models\xring2\xring-ai2.0-0.8b-q8_0.gguf -OutType q8_0
param(
    [Parameter(Mandatory = $true)][string]$ModelDir,
    [Parameter(Mandatory = $true)][string]$OutFile,
    [ValidateSet("q8_0", "q4_k_m", "f16", "bf16")][string]$OutType = "q8_0"
)
$ErrorActionPreference = "Stop"
$Root = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
$ModelDir = (Resolve-Path $ModelDir).Path
$OutFile = [System.IO.Path]::GetFullPath((Join-Path (Get-Location) $OutFile))
New-Item -ItemType Directory -Force -Path (Split-Path $OutFile) | Out-Null
$env:PYTHONPATH = Join-Path $Root "llama.cpp\gguf-py"
$env:PYTHONIOENCODING = "utf-8"
& (Join-Path $Root ".venv\Scripts\python.exe") (Join-Path $Root "llama.cpp\convert_hf_to_gguf.py") $ModelDir --outfile $OutFile --outtype $OutType
if ($LASTEXITCODE -ne 0) { throw "convert_hf_to_gguf.py failed ($LASTEXITCODE)" }
Get-Item $OutFile | Select-Object FullName, Length
