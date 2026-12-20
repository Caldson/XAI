"""下载 Qwen/Qwen3.5-0.8B 基础模型（国内优先 ModelScope，失败回退 hf-mirror）。"""
from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DIR = ROOT / "models" / "Qwen3.5-0.8B"
FILES = [
    "config.json", "chat_template.jinja", "merges.txt",
    "model.safetensors-00001-of-00001.safetensors", "model.safetensors.index.json",
    "preprocessor_config.json", "tokenizer.json", "tokenizer_config.json",
    "vocab.json", "video_preprocessor_config.json",
]
SOURCES = [
    "https://www.modelscope.cn/models/Qwen/Qwen3.5-0.8B/resolve/master/",
    "https://hf-mirror.com/Qwen/Qwen3.5-0.8B/resolve/main/",
]


def download(url: str, target: Path) -> bool:
    curl = shutil.which("curl")
    if not curl:
        print("需要 curl 命令", file=sys.stderr)
        return False
    result = subprocess.run([curl, "-L", "--retry", "3", "--retry-all-errors", "--max-time", "1800", "-s", url, "-o", str(target)])
    return result.returncode == 0 and target.exists() and target.stat().st_size > 0


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dir", default=str(DEFAULT_DIR))
    args = parser.parse_args()
    target = Path(args.dir)
    target.mkdir(parents=True, exist_ok=True)
    for filename in FILES:
        path = target / filename
        if path.exists() and path.stat().st_size > 0:
            print(f"已存在 {filename} ({path.stat().st_size:,} bytes)")
            continue
        for base in SOURCES:
            print(f"下载 {filename} <- {base}")
            if download(base + filename, path):
                print(f"  完成 {filename} ({path.stat().st_size:,} bytes)")
                break
        else:
            print(f"下载失败：{filename}", file=sys.stderr)
            return 1
    print(f"模型已下载到 {target}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
