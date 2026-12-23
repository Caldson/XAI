# Build a multimodal projector (mmproj) GGUF from a Qwen3.5 HF directory.
# The vision tower is NOT part of a text GGUF export, so image input needs a
# separate mmproj file loaded next to the text GGUF:
#   llama-mtmd-cli -m <text.gguf> --mmproj <mmproj.gguf> --image <img> -p "..."
#   llama-server  -m <text.gguf> --mmproj <mmproj.gguf> ...
# Example:
#   .\model\xring2\make_mmproj.ps1 -BaseDir .\models\Qwen3.5-0.8B -OutFile .\models\xring2\mmproj-qwen3.5-0.8b.gguf
param(
    [string]$BaseDir = ".\models\Qwen3.5-0.8B",
    [string]$OutFile = ".\models\xring2\mmproj-qwen3.5-0.8b.gguf"
)
$ErrorActionPreference = "Stop"
$Root = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
$BaseDir = (Resolve-Path $BaseDir).Path
$OutFile = [System.IO.Path]::GetFullPath((Join-Path (Get-Location) $OutFile))
$env:PYTHONPATH = Join-Path $Root "llama.cpp\gguf-py"
$env:PYTHONIOENCODING = "utf-8"
& (Join-Path $Root ".venv\Scripts\python.exe") (Join-Path $Root "llama.cpp\convert_hf_to_gguf.py") $BaseDir --mmproj --outfile $OutFile
if ($LASTEXITCODE -ne 0) { throw "mmproj conversion failed ($LASTEXITCODE)" }
Get-Item $OutFile | Select-Object FullName, Length
