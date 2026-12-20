r"""Upload the XAI model to Hugging Face.

Usage (PowerShell):
  $env:HF_HOME = "C:\Users\minec\Desktop\项目\GitHub\XAI\.hf_home"
  .venv\Scripts\python.exe huggingface\upload.py

Requires `hf auth login` (or HF_TOKEN) with write access.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

from huggingface_hub import HfApi

ROOT = Path(__file__).resolve().parent.parent
MODEL_DIR = ROOT / "models" / "xring-ai-0.8b"
GGUF = ROOT / "models" / "xring-ai-0.8b-q8_0.gguf"
CARD = ROOT / "huggingface" / "README.md"
REPO_ID = os.environ.get("XAI_HF_REPO", "Caldson/xring-ai-0.8b")


def main() -> int:
    api = HfApi()
    who = api.whoami()
    print(f"[hf] logged in as {who.get('name')} -> {REPO_ID}", flush=True)
    api.create_repo(REPO_ID, repo_type="model", exist_ok=True)
    print("[hf] uploading model folder (safetensors + tokenizer + config) ...", flush=True)
    api.upload_folder(folder_path=str(MODEL_DIR), repo_id=REPO_ID, repo_type="model")
    print("[hf] uploading GGUF ...", flush=True)
    if GGUF.exists():
        api.upload_file(path_or_fileobj=str(GGUF), path_in_repo=GGUF.name, repo_id=REPO_ID, repo_type="model")
    print("[hf] uploading model card ...", flush=True)
    api.upload_file(path_or_fileobj=str(CARD), path_in_repo="README.md", repo_id=REPO_ID, repo_type="model")
    print(f"[hf] done: https://huggingface.co/{REPO_ID}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
