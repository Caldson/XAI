"""下载 shibing624/alpaca-zh 中文指令数据集（alpaca_gpt4_data_zh.json）。"""
from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_FILE = ROOT / "data" / "alpaca_gpt4_data_zh.json"
SOURCES = [
    "https://hf-mirror.com/datasets/shibing624/alpaca-zh/resolve/main/alpaca_gpt4_data_zh.json",
    "https://huggingface.co/datasets/shibing624/alpaca-zh/resolve/main/alpaca_gpt4_data_zh.json",
]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", default=str(DEFAULT_FILE))
    args = parser.parse_args()
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    if out.exists() and out.stat().st_size > 1_000_000:
        print(f"已存在 {out} ({out.stat().st_size:,} bytes)")
        return 0
    curl = shutil.which("curl")
    if not curl:
        print("需要 curl 命令", file=sys.stderr)
        return 1
    for url in SOURCES:
        print(f"下载 {url}")
        result = subprocess.run([curl, "-L", "--retry", "3", "--retry-all-errors", "--max-time", "1800", "-s", url, "-o", str(out)])
        if result.returncode == 0 and out.exists() and out.stat().st_size > 1_000_000:
            print(f"完成 {out} ({out.stat().st_size:,} bytes)")
            return 0
    print("下载失败", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
