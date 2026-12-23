r"""Create/update the xring-ai1.0:0.8b Hugging Face Docker Space.

Usage (PowerShell):
  $env:HF_HOME = "C:\Users\minec\Desktop\项目\GitHub\XAI\.hf_home"
  .venv\Scripts\python.exe huggingface\space\deploy.py            # create + upload
  .venv\Scripts\python.exe huggingface\space\deploy.py --wait     # ... and wait for RUNNING
  .venv\Scripts\python.exe huggingface\space\deploy.py --status   # print runtime stage only

Notes:
- The token is read from HF_HOME\token (written by `hf auth login`) or HF_TOKEN.
  Never pass it on the command line or write it into a file.
- `huggingface.co` is unreachable from this machine by default, so the script
  probes it and falls back to https://hf-mirror.com unless HF_ENDPOINT is set.
  Space *creation* may still require a direct HF connection; pass
  --endpoint https://hf-mirror.com to try the mirror explicitly.
- Only the files needed to build the Space are uploaded (README.md, Dockerfile,
  start.sh). The 812 MB GGUF is downloaded by the Docker build from the public
  model repo, so nothing heavy is pushed from here.
"""
from __future__ import annotations

import argparse
import os
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SPACE_DIR = Path(__file__).resolve().parent
DEFAULT_REPO = "Caldson/xring-ai-chat"
MODEL_REPO = "Caldson/xring-ai-0.8b"
UPLOAD_IGNORE = ["deploy.py", "__pycache__/*", "*.pyc", ".git*"]


def reachable(url: str, timeout: float = 6.0) -> bool:
    try:
        request = urllib.request.Request(url, method="HEAD", headers={"user-agent": "xring-ai-deploy/1.0"})
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return 200 <= response.status < 500
    except Exception:
        return False


def configure_environment(endpoint: str | None) -> str:
    os.environ.setdefault("HF_HOME", str(ROOT / ".hf_home"))
    if endpoint:
        os.environ["HF_ENDPOINT"] = endpoint.rstrip("/")
    elif "HF_ENDPOINT" not in os.environ:
        if reachable("https://huggingface.co/api/models/" + MODEL_REPO, 5.0):
            os.environ["HF_ENDPOINT"] = "https://huggingface.co"
        else:
            os.environ["HF_ENDPOINT"] = "https://hf-mirror.com"
            print("[hf] huggingface.co unreachable; using https://hf-mirror.com", flush=True)
    return os.environ["HF_ENDPOINT"]


def space_urls(repo_id: str) -> tuple[str, str]:
    owner, name = repo_id.split("/", 1)
    page = f"https://huggingface.co/spaces/{repo_id}"
    subdomain = f"{owner}-{name}".lower().replace(".", "-").replace("_", "-")
    return page, f"https://{subdomain}.hf.space"


def print_status(api, repo_id: str) -> None:
    try:
        runtime = api.get_space_runtime(repo_id)
    except Exception as error:  # noqa: BLE001 - mirror/API may not expose this
        print(f"[hf] runtime status unavailable: {error}", flush=True)
        return
    stage = getattr(runtime, "stage", None) or str(runtime)
    hardware = getattr(runtime, "hardware", None)
    print(f"[hf] stage={stage} hardware={hardware}", flush=True)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", default=os.environ.get("XAI_HF_SPACE", DEFAULT_REPO), help="Space repo id (owner/name)")
    parser.add_argument("--endpoint", default=os.environ.get("HF_ENDPOINT"), help="HF endpoint override")
    parser.add_argument("--wait", action="store_true", help="poll until the Space is RUNNING")
    parser.add_argument("--timeout", type=int, default=1800, help="seconds to wait with --wait (default 1800)")
    parser.add_argument("--status", action="store_true", help="only print the current Space runtime stage")
    args = parser.parse_args()

    endpoint = configure_environment(args.endpoint)

    from huggingface_hub import HfApi

    api = HfApi()
    repo_id = args.repo
    page, direct = space_urls(repo_id)

    try:
        who = api.whoami()
    except Exception as error:  # noqa: BLE001
        print(f"[hf] whoami failed via {endpoint}: {error}", flush=True)
        print("[hf] check HF_HOME/token or HF_TOKEN; for hf-mirror.com set HF_ENDPOINT=https://hf-mirror.com", flush=True)
        return 2
    print(f"[hf] logged in as {who.get('name')} via {endpoint}", flush=True)

    if args.status:
        print_status(api, repo_id)
        return 0

    try:
        api.create_repo(repo_id, repo_type="space", space_sdk="docker", exist_ok=True)
        print(f"[hf] space ready: {page}", flush=True)
    except Exception as error:  # noqa: BLE001
        print(f"[hf] create_repo failed: {error}", flush=True)
        print("[hf] direct huggingface.co access is required to create a Space;", flush=True)
        print("[hf] use the Worker proxy (see docs/cloud-model-plan.md) or retry when direct HF works.", flush=True)
        return 3

    api.upload_folder(
        folder_path=str(SPACE_DIR),
        repo_id=repo_id,
        repo_type="space",
        ignore_patterns=UPLOAD_IGNORE,
        commit_message="Deploy xring-ai1.0:0.8b llama.cpp server",
    )
    print(f"[hf] uploaded README.md, Dockerfile, start.sh -> {page}", flush=True)
    print(f"[hf] space page:   {page}", flush=True)
    print(f"[hf] direct URL:   {direct}", flush=True)
    print(f"[hf] openai base:  {direct}/v1", flush=True)

    if args.wait:
        deadline = time.time() + args.timeout
        last = None
        while time.time() < deadline:
            try:
                runtime = api.get_space_runtime(repo_id)
                stage = getattr(runtime, "stage", None)
            except Exception as error:  # noqa: BLE001
                print(f"[hf] status error: {error}", flush=True)
                stage = None
            if stage != last:
                print(f"[hf] stage={stage}", flush=True)
                last = stage
            if stage in ("RUNNING", "PAUSED", "STOPPED"):
                break
            time.sleep(10)
        else:
            print("[hf] timed out waiting for RUNNING; check the Space page logs", flush=True)
            return 4
    return 0


if __name__ == "__main__":
    sys.exit(main())
