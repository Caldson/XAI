"""Create the Ollama-friendly GGUF (no embedded thinking chat template).

Qwen3.5's GGUF chat template advertises thinking support, so Ollama defaults to
``think=true`` and the 0.8B model can spend its whole budget in the reasoning
trace.  Ollama uses the GGUF's embedded template (capability: thinking) instead
of the Modelfile TEMPLATE.  Removing ``tokenizer.chat_template`` from a copy of
the GGUF lets the Modelfile's explicit non-thinking ChatML template take effect.

Usage (from the repository root):
  .venv\\Scripts\\python.exe model\\make_ollama_gguf.py
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", default="models/xring-ai-0.8b-q8_0.gguf")
    parser.add_argument("--output", default="models/xring-ai-0.8b-q8_0-ollama.gguf")
    parser.add_argument("--llama-cpp", default="llama.cpp")
    args = parser.parse_args()

    source = (ROOT / args.input).resolve() if not Path(args.input).is_absolute() else Path(args.input)
    target = (ROOT / args.output).resolve() if not Path(args.output).is_absolute() else Path(args.output)
    tool = ROOT / args.llama_cpp / "gguf-py" / "gguf" / "scripts" / "gguf_new_metadata.py"
    if not source.exists():
        print(f"input GGUF not found: {source}", file=sys.stderr)
        return 2
    if not tool.exists():
        print(f"gguf_new_metadata.py not found: {tool}\nClone https://github.com/ggml-org/llama.cpp first.", file=sys.stderr)
        return 2
    env = os.environ.copy()
    env["PYTHONPATH"] = str((ROOT / args.llama_cpp / "gguf-py").resolve())
    command = [
        sys.executable,
        str(tool),
        str(source),
        str(target),
        "--remove-metadata",
        "tokenizer.chat_template",
        "--force",
    ]
    print("Running:", " ".join(command))
    subprocess.run(command, check=True, env=env)
    print(f"Wrote {target}")
    print("Now run: cd models && ollama create xring-ai1.0:0.8b -f Modelfile.xring-ai")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
